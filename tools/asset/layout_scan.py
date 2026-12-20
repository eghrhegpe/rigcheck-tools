"""layout_scan.py — 存放规范闸门（layout）的实现体（R43-F2 从 run.py 拆出）

run.py 只留编排层：`cmd_layout` 由这里导入，doctor / argparse 调用点不变。
判据仍是「文件住哪、叫什么」，不管几何；硬违规退出码 1（中间件入资产目录 /
模型混参考图夹 / asset.json 副本），软项 [S] 是存量收编清单。规范全文与词表：
`docs/002-ASSET_STANDARD.md` §存放与命名（2026-11-28 定）。

拆出理由：这段自带常量表 + 目录识别 + 扫描 + 打印，与 run.py 其余子命令无共享
状态，界面对外部只有 `cmd_layout`（并被 `test_layout_names.py` 通过 run.py 引用
`_is_model_dir`）。run.py 仍 re-export 该名字，旧测试不动。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from proc_io import write_json  # noqa: E402
from infrastructure.registry import slots           # 槽位名单一事实源
from infrastructure.registry import status_scan  # 模型目录名/资产目录识别的单一事实源（R19-F6）
from rigcheck_util import pad as _pad
from rigcheck_util import ASSET_VOLUMES

_UNSET = object()  # R8-F5：区分「调用方没传」与「显式传 None」


# ── 存放规范闸门（layout）：与 gate/budget 互补，管「文件住哪、叫什么」，不管几何 ──
# 硬违规退出码 1（中间件入资产目录 / 模型混参考图夹 / asset.json 副本）；
# 软项 [S] 是存量收编清单（旧目录名、无法识别视角的图）。规范全文与词表：
# ../002-ASSET_STANDARD.md §存放与命名（2026-11-28 定）。
LAYOUT_SANDBOX_RE = re.compile(r"^(?:.+?-)?三视图$")   # <服装>-三视图 / 三视图
# 交付目录是标准形状（docs/002 §十一 表格），不是历史遗留——原先误列进 LEGACY，
# 导致**每个做完绑定的资产**都永久挂一条「待收编」，做了对的事反而被记账。
LAYOUT_DELIVERY_DIRS = set(slots.DELIVER)   # 槽位名真源 slots.py
# 模型目录命名法 v3（docs/002 §11.1.1、docs/148，2026-11-30）：严格文件夹 + 宽容扩展名。
# 新规范：`生成源（<生成端>-<版本>）`，可选二级选项名（智能网格/高精度/原始）+ 三级变体（v1..vN）。
# 识别只认「生成源」这个定死常量，格式看扩展名不靠目录名——新生成端（hy3d/腾讯混元…）不用回来改词表。
# 旧格式前缀名（obj原始模型/obj智能拓扑模型/glb高精度模型…）作 LEGACY 双轨兜底：存量未迁移时不判「生成件丢失」。
# R19-F6：判定**整体**收敛到 status_scan.is_model_dir_name 单一入口（此前两处独立定义实测漂移：
# `-变体` 尾 run 认 status 不认、LEGACY 字符类 \w vs [^\s`|/] 不一致、空目录红旗子串判过宽。
# 对照矩阵 test_layout_names.py）。
LAYOUT_MODEL_DIRS = status_scan.MODEL_DIRS_EXTRA   # 兼容别名（旧引用名）


def _is_model_dir(name: str) -> bool:
    return status_scan.is_model_dir_name(name)
LAYOUT_LEGACY_DIRS = {                                  # 旧目录名：不判死，迁移时并入
    "models", "3d模型", "3D模型", "obj模型", "三视图参考", "参考立绘", "views",
    "生成基础建模", "身体能动后再绑定的衣服", "parts", "常服-分件图",
}
LAYOUT_VIEW_TOKENS = ("front", "side", "back", "left", "right", "threeq",
                      "正面", "背面", "侧面", "左侧", "右侧", "正视图", "三视图",
                      "前视图", "后视图", "侧视图")
# 三视图夹里还有两类**合法**输入，它们不是"看不出视角"，只是不是视角图：
#   T 姿图（ImageGen 从立绘炼出来喂 3D 生成）/ 原始立绘（做三视图之前的素材本身）。
# 判成"无法识别视角"会逼人把合法输入改名或挪走（2026-11-29 实测 14 条）。
LAYOUT_REF_TOKENS = ("t姿态", "tpose", "t-pose", "原立绘", "原始立绘", "ai生成", "立绘原图")
LAYOUT_IMG_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
# `.zip` 不在此列：`*-动作.zip` 是动画交付输入不是中间件（2026-11-29 实测 7 条误伤）。
LAYOUT_MID_EXTS = {".py", ".log", ".html", ".json", ".blend1"}   # 禁入资产目录
LAYOUT_SCRATCH = ".work"   # 官方中间件区（docs/002 §九），整棵豁免，不判存放
LAYOUT_MODEL_EXTS = {".glb", ".gltf", ".blend", ".fbx", ".obj", ".vrm", ".pmx"}
# 存储 v2（docs/138）：参考图槽位目录 = 权威层（Charakuru 式，代码按路径找图不猜名）。
# 单服装资产直接放资产根下，多服装资产放进服装层目录里——两种位置都是标准形状，都豁免。
LAYOUT_STD_REF_DIR = "参考图"


def _is_outfit_dir(dd: Path) -> bool:
    """服装层目录（存储 v2）：含 参考图/ 或 绑定成品/ 或任一模型目录的一级子目录。
    判据要求「子目录」里含标准件——单服装存量资产平铺（根下直接 *-三视图/）不触发此判据，
    继续走 LAYOUT_SANDBOX_RE 的 [S] 记账。空目录/未命名杂目录不触发，落回「未识别目录」。
    交付目录按**前缀**认（slots.is_deliver_dir）：成品区标准形状是
    `绑定工作区（<生成线>）`（docs/738 方案 F），精确名匹配把 dist 六个服装层
    全判成「未识别目录」（2026-12-04 实测）。"""
    if (dd / "freeze.json").is_file():
        return True   # 已冻结待交付的服装层（清单先进仓、成品后落）：dist 实测形状
    for c in dd.iterdir():
        if c.is_dir() and (c.name == LAYOUT_STD_REF_DIR
                           or slots.is_deliver_dir(c.name)
                           or _is_model_dir(c.name)):
            return True
    return False


def _layout_scan(d: Path) -> dict:
    hard: list[str] = []
    soft: list[str] = []
    info: list[str] = []

    for dd in sorted(p for p in d.iterdir() if p.is_dir()):
        n = dd.name
        if n == LAYOUT_SCRATCH:
            continue                    # 中间件区（docs/002 §九）：内容一律不判
        if n in LAYOUT_DELIVERY_DIRS:
            continue                    # 交付目录是标准形状，不判
        if n == LAYOUT_STD_REF_DIR:
            continue                    # 参考图槽位目录（存储 v2 权威层，docs/138）：标准形状，不判
        if n in (slots.ARTBOOK, slots.POOL):
            # 资产级参考区（docs/138 补记）：设定集=官方设定资料页（跨服装、非生成输入），
            # 选稿池=选服装候选立绘。两者都住在资产根、不是服装层，收纳的只有图。
            continue
        if _is_outfit_dir(dd):
            continue                    # 服装层目录（docs/138）：内含 参考图/ 或 绑定成品/ 或模型目录
        if n.startswith(("dbg_", "diag_")):
            hard.append(f"中间件目录：{n}/")
        elif n.startswith("_"):
            # 历史临时/早期生成件目录（如 `_gen_quad_single`）。**不判死**：
            # 改名的收益已被证伪——目录里 .html/.zip 仍按扩展名判违规，实测 5→5 条不变，
            # 只是把「中间件目录」换成「中间件文件」。留作归位清单（2026-11-29）。
            soft.append(f"历史临时目录（归位或加来源后缀）：{n}/")
        elif _is_model_dir(n):
            continue
        elif LAYOUT_SANDBOX_RE.match(n):
            # 存储 v2：旧 *-三视图/ 降为存量软项——新资产走 参考图/ 槽位目录或 refs 登记（docs/138），
            # 不再免判。软项而非硬项：存量 12 件资产参考图全在此，不搬家、记账即可。
            soft.append(f"存量三视图夹（v2 建议迁 参考图/ 或 refs 登记，docs/138）：{n}/")
        elif n in LAYOUT_LEGACY_DIRS:
            soft.append(f"历史遗留目录（并入标准目录）：{n}/")
        else:
            soft.append(f"未识别目录（定名后并入）：{n}/")

    for p in sorted(d.rglob("*")):
        if p.is_dir():
            continue
        rel = p.relative_to(d).as_posix()
        depth = rel.count("/")
        name, ext = p.name, p.suffix.lower()
        parent = p.parent.name
        if LAYOUT_SCRATCH in p.relative_to(d).parts[:-1]:
            continue                    # .work 里的脚本/报告不进存放判定（官方中间件区）
        if name == "asset.json":
            if depth > 0:
                hard.append(f"子目录 asset.json 旧副本（AGENTS：一律删）：{rel}")
        elif re.fullmatch(r"asset.*candidate.*\.json", name):
            # 候选台账：docs/702 约定「主指针未翻时候选留根」，不是旧副本也不是散落草稿。
            # 判它是中间件会逼人删掉交付证据（2026-11-29 莲图集版）。
            info.append(f"候选台账（主指针未翻时留根，翻指针后改名 asset.json）：{rel}")
        elif name == "局部重绘候选.json":
            # GUI 数据件（docs/717）：人工确认的局部重绘候选，viewer 只读渲染红/绿框；
            # 不是中间件草稿，删了 GUI 就没图可看。
            info.append(f"局部重绘候选数据（GUI 只读，docs/717）：{rel}")
        elif name in ("G2贴图观感.json", "G2贴图观感.json"):
            # GUI 数据件（docs/204）：UV→贴图桥接检查的登记载体，每项带 detail 现状 + how 补法，
            # viewer 贴图观感卡读它；不是中间件草稿。判中间件会逼人删掉桥接检查数据。
            info.append(f"贴图观感登记数据 G2贴图观感.json（GUI 只读，docs/204）：{rel}")
        elif name == "freeze.json":
            # 冻结层清单（pack_stage.py --mode freeze 写，2026-12-03 成品区裁定）：
            # dist 的「清单进 git、字节挂 Release」设计里它就是交付台账，不是中间件草稿。
            # 判硬违规会逼人在成品仓根删自己的清单。
            info.append(f"冻结层清单（pack_stage 写，随 dist 提交）：{rel}")
        elif name == status_scan.MATERIAL_FILE:
            # 素材标记（A7，docs/1006 §四）：run.py material 写的机读出口，status 消费；
            # 判中间件会逼人删标记 → 黄旗复挂，等于逼人二选一。
            info.append(f"素材标记（生成件按素材收，不走验收；docs/1006 §四）：{rel}")
        elif name.startswith(("dbg_", "diag_")):
            hard.append(f"中间件文件：{rel}")
        elif ext in LAYOUT_MID_EXTS:
            hard.append(f"中间件/脚本文件（禁入资产目录）：{rel}")
        elif parent == LAYOUT_STD_REF_DIR or LAYOUT_STD_REF_DIR in p.relative_to(d).parts[:-1]:
            # 参考图槽位目录（docs/138）内一律是合法参考素材：固定槽位名（views/front.png…）
            # 不再走视角词表猜测；子目录 原始立绘/、手办图/、views/ 同判。
            if ext in LAYOUT_IMG_EXTS:
                continue
            soft.append(f"参考图目录内非图片：{rel}")
        elif LAYOUT_SANDBOX_RE.match(parent) and depth >= 1:
            if ext in LAYOUT_MODEL_EXTS:
                hard.append(f"参考图夹里混模型：{rel}")
            elif ext not in LAYOUT_IMG_EXTS:
                soft.append(f"三视图夹里非图片：{rel}")
            elif (any(t in name.lower() for t in LAYOUT_REF_TOKENS)
                  or re.search(r"[-_]t$", p.stem, re.I)):   # `静羽-心愿-T.png`：T 缀在词尾
                info.append(f"参考素材（T 姿图/原始立绘，不是视角图；v2 建议迁 参考图/，docs/138）：{rel}")
            elif not any(t in name for t in LAYOUT_VIEW_TOKENS):
                soft.append(f"无法识别视角（迁 参考图/ 固定槽位或登记 refs，docs/138）：{rel}")
        elif depth == 0:
            if ext in LAYOUT_MODEL_EXTS:
                hard.append(f"模型在根目录（进 obj原始模型/ 或 模型输出/）：{name}")
            elif ext in LAYOUT_IMG_EXTS:
                soft.append(f"散图在根目录（进 参考图/ 槽位或 *-三视图/）：{name}")
            elif not p.stat().st_size:
                soft.append(f"空文件：{name}")
            elif ext == ".md":
                pass  # 资产自己的说明（说明.md / README）放根目录是约定
            else:
                soft.append(f"根目录杂项文件：{name}")

    if not status_scan.ledger_path(d, status_scan.auto_bind_root(d.parent)).exists():
        info.append("asset.json：无（绑骨验收后由 deliver 生成，不手填；成品区有账则跨根认）")
    if not (d / "说明.md").exists():
        soft.append("缺 说明.md（资产自己的说明放根目录）")
    if "-" not in d.name:
        soft.append("目录名不符合 <作品>-<角色> 约定")
    return {"asset": d.name, "hard": hard, "soft": soft, "info": info}


def cmd_layout(a, json_out=_UNSET) -> int:
    # R8-F5：doctor 显式传 json_out=None；argparse 路径不传 → 读 --json
    if json_out is _UNSET:
        json_out = getattr(a, "json", None)
    root = Path(a.path)
    # 树根识别（2026-12-04 六仓布局）：主仓根有 `_rigcheck/`；assets 仓根有 `.invar-only`；
    # dist 仓根有 `pack_stage.py`。三种根都要下钻枚举资产目录，仓根本身不是资产目录——
    # 旧判据只认 `_rigcheck`，`layout rigcheck-dist` 把 dist 根当一个资产，
    # 判出 3 条假硬违规「子目录 asset.json 旧副本」，真资产树 0 件。
    from paths_hash import is_tool_repo_root, tool_repo_root, main_repo_root
    tr = tool_repo_root(root)
    is_tree = ((root / "_rigcheck").exists()
               or (root / ".invar-only").is_file()
               or (root / "pack_stage.py").is_file()
               or is_tool_repo_root(root)
               or ((tr / "architecture.json").is_file()
                   and main_repo_root(tr).resolve() == root.resolve()))
    if is_tree:
        # 顶层目录 ≠ 资产目录。`upstream/`（.gitignore 里的第三方下载区）、`reports/`、
        # `docs/` 都不参与存放判定——曾扫出 864 条假硬违规，把真违规埋掉（2026-11-29）。
        # 嵌套仓（rigcheck-assets / rigcheck-dist）住在本根下面时一并下钻，按资产名去重。
        assets, seen = [], set()

        def _collect(base: Path):
            for q in sorted(base.iterdir()):
                if (q.is_dir() and not q.name.startswith(("_", "."))
                        and status_scan._is_asset_dir(q) and q.name not in seen):
                    seen.add(q.name)
                    assets.append(q)

        _collect(root)
        for sub in ASSET_VOLUMES:
            if (root / sub).is_dir():
                _collect(root / sub)
    else:
        assets = [root]
    recs = [_layout_scan(d) for d in assets]
    hard_n = sum(len(r["hard"]) for r in recs)

    print(f"\n存放规范闸门 layout（{len(recs)} 个资产目录）\n")
    print(_pad("资产", 40) + _pad("硬", 4) + _pad("软", 4) + "判定")
    for r in recs:
        verdict = "BLOCKED" if r["hard"] else ("待收编" if r["soft"] else "PASS")
        print(_pad(r["asset"], 40) + _pad(str(len(r["hard"])), 4)
              + _pad(str(len(r["soft"])), 4) + verdict)

    for r in recs:
        items = ([("[H]", x) for x in r["hard"]] + [("[S]", x) for x in r["soft"]]
                 + [("[i]", x) for x in r["info"]])
        if not items:
            continue
        print(f"\n== {r['asset']} ==")
        for tag, x in items[:18]:
            print(f"  {tag} {x}")
        if len(items) > 18:
            print(f"  … 还有 {len(items) - 18} 条（--json 看全量）")

    if json_out:
        out = Path(json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        write_json(out, {"records": recs}, indent=1)
        print(f"\njson → {out}")
    print("\n[H] 硬违规=违反存放纪律；[S] 软项=存量待收编；[i] 提示。规范全文：docs/002-ASSET_STANDARD.md §存放与命名。")
    return 1 if hard_n else 0