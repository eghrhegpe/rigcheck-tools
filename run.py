# AI生成
"""run.py — 一条命令跑完整条出库链路（编排层，不含判据）

之前出库要手敲 4~5 条命令、自己拼路径、自己把结果喂给 manifest。这个文件把顺序固定下来，
引擎脚本（glb_gate / check_bind / probe_deform / anim_probe / manifest …）一律不改，只负责串起来。

    python _rigcheck\run.py budget .                     # 入场预算（面/骨/面骨比），不是闸门
    python _rigcheck\run.py gate .                       # 整棵资产树结构闸门
    python _rigcheck\run.py deliver --asset ch_x --blend a.blend --glb a.glb
    python _rigcheck\run.py audit --blend a.blend        # 权重体检 + 错绑统计
    python _rigcheck\run.py where --blend a.blend --bone chest --deg 15
    python _rigcheck\run.py layout .                     # 存放规范闸门：目录形状/中间件/命名

deliver 依次做：结构 → 绑定 → 合成形变 → 自带动作 → 固化 asset.json，
报告落 reports/<asset>_{gate,deform,anim}.json。
退出码：0 = 未 BLOCKED；1 = BLOCKED；2 = 子步骤崩溃（R21-F4：rc≥2 不固化，防旧读数顶替本轮）。
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import registry
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import slots           # 槽位名单一事实源
import paths
import status_scan  # run.py status 的实现体（同目录，纯 stdlib 不开 Blender）
import code_index  # 符号/引用反查的实现体（R44-F2/F3，纯 AST 只读）
import gate_cache  # 判词缓存（工作树指纹 → 复用上次输出）
import blender_path  # Blender 可执行文件发现的唯一实现
from layout_scan import _is_model_dir, cmd_layout  # 存放规范闸门实现体（R43-F2；_is_model_dir 供旧测试）
from stage_docs import STAGE_DOCS, ASSET_SEG  # noqa: F401  纯数据单源（2026-12-12，断 docs 3 元环）
from rigcheck_util import pad as _pad, ensure_utf8_stdio, write_json  # 纯 Python 侧唯一实现（status_scan 共用）
from rigcheck_util import asset_dir_candidates, repo_rel, default_asset_root  # 账本搬家：资产目录枚举域跨三仓根（2026-12-03）
from rigcheck_util import sha256_of  # 分块 sha：大 .blend/.glb 不整块进内存（R43 口径）
from rigcheck_util import is_reports_under  # 证据落点闸：只认 _rigcheck/reports/bindgate/
from rigcheck_util import BUDGET_TIERS, BONES_MIN, _ratio_band, rule_rev  # 预算分档/档位口径（R15-F4：下沉到 util，断开 rigfit→run 反向依赖）
from rigcheck_util import RATIO_BAND_SMOOTH, RATIO_BAND_DOABLE, RATIO_BAND_HARD_SPLIT
from rigcheck_tools import TOOLS, DELIVER_CHAIN, BLENDER_KINDS, runner_kind  # 编排脚本名集中台账（R15-F1/F8）+ deliver 三向映射（R15-F2/F9）

HERE = Path(__file__).resolve().parent
REPORTS = HERE / "reports"
ROOT = HERE.parent
_UNSET = object()  # R8-F5：区分「调用方没传」与「显式传 None」
_LAST_STATUS_DOC = None  # 同进程内 status 刚现算的 doc；doctor/status_schema 复用它（D8，2026-12-09）

# 每个脚本默认回显哪些行（不写就是全吞，-v 才全打印）。
# R15-F1/F8：不再手写——从 rigcheck_tools.TOOLS 的 digest 字段派生，脚本名与摘要同源。
DIGEST = {m["file"]: m["digest"] for m in TOOLS.values() if m.get("digest")}


def _script(name: str) -> str:
    """台账键 → 文件名（等价旧字面量 "x.py"）。未知键 KeyError，逼登记。"""
    return TOOLS[name]["file"]


# 入场预算：只比对 asset.json 里已有的字段，不看权重、不开 Blender。
# 三角面口径来自 VRChat 官方分档与手游二次元行业口径；骨数是工程取值（自定，非外标）。
# R15-F4：BUDGET_TIERS / _ratio_band 已下沉 rigcheck_util（上面 import），此处不再定义。
# 保留模块级名字 `run.BUDGET_TIERS`（from-import 已绑定）供旧调用方 dot 取用。


def cmd_budget(a) -> int:
    root = Path(a.path)
    if root.is_file():
        files = [root]
    else:
        # 账本搬家（2026-12-03）：root.rglob 只够着本仓，账本权威在 dist——
        # 改走候选根 + ledger_path 跨根认，按 resolve 去重（assets 根与 dist 根会撞同一份账）。
        files, seen = [], set()
        bind_self = status_scan.auto_bind_root(root.parent)
        direct = status_scan.ledger_path(root, bind_self)   # root 本身就是资产目录时
        if direct.is_file():
            files.append(direct)
            seen.add(direct.parent.name)
        for base in asset_dir_candidates(root):
            bind = status_scan.auto_bind_root(base)
            for ad in sorted(base.iterdir()):
                if not ad.is_dir() or ad.name in seen:
                    continue
                lp = status_scan.ledger_path(ad, bind)
                if lp.is_file():
                    seen.add(ad.name)   # 同名资产跨候选根只报一次（搬家过渡期两头都有账）
                    files.append(lp)
    if not files:
        _die(f"{root} 下没有 asset.json")
    tier = BUDGET_TIERS[a.tier]
    rows, bad = [], 0
    for f in files:
        j = json.loads(f.read_text(encoding="utf-8"))
        g, r = j.get("geometry", {}), j.get("rig", {})
        tri, bones = int(g.get("triangles") or 0), int(r.get("joints") or 0)
        morph = int(r.get("morph_targets") or 0)
        ratio = tri / bones if bones else 0.0
        over = []
        if tri > tier["tri"]:
            over.append("OVER_TRI")
        if bones < tier["bones"]:
            over.append("BONES_LOW")
        if over:
            bad += 1
        rows.append((f.parent.name, tri, bones, ratio, morph, " ".join(over) or "OK"))

    bone_txt = f"{tier['bones']} 骨" if tier["bones"] else "不查骨数"
    print(f"\n入场预算 tier={a.tier}（{tier['tri']:,} 三角面 / {bone_txt}）\n")
    print(_pad("资产", 34) + _pad("三角面", 13) + _pad("骨", 6) + _pad("面/骨", 20)
          + _pad("表情", 6) + "判定")
    for name, tri, bones, ratio, morph, verdict in rows:
        print(_pad(name, 34) + _pad(f"{tri:,}", 13) + _pad(str(bones), 6)
              + _pad(f"{ratio:,.0f} {_ratio_band(ratio)}", 20) + _pad(str(morph), 6) + verdict)
    print(f"\n面/骨分带：≤{RATIO_BAND_SMOOTH:,} 顺 / ≤{RATIO_BAND_DOABLE:,} 可做 / "
          f"≤{RATIO_BAND_HARD_SPLIT:,} 硬分段必现 / >{RATIO_BAND_HARD_SPLIT:,} 这根骨绑不动这块面")
    print("门槛来源：三角面=VRChat 与手游行业口径；骨数=工程取值（自定，非外标）。")
    print(f"BONES_LOW = 未达该 tier 的目标骨数（如 pc={BUDGET_TIERS['pc']['bones']}），不等于不合格——"
          f"合规下限是 ≥{BONES_MIN} 且含手指链（AGENTS 绑骨入口），73 骨 Rigify 件照样 PASS_WITH_LIMITS。")
    print("这不是出库闸门：超标不等于资产坏，等于这份网格不该直接进绑定。")
    if getattr(a, "json", ""):
        write_json(a.json, {
            "tool": "budget", "tier": a.tier,
            # 判据版本随读数冻结（docs/738 方案 A）：阈值一改，旧 JSON 的判词可识别过期。
            "tool_rev": rule_rev("budget"),
            "limits": {"tri": tier["tri"], "bones": tier["bones"]},
            "rows": [{"asset": name, "triangles": tri, "bones": bones,
                      "ratio": round(ratio, 2), "morph_targets": morph,
                      "flags": (verdict if verdict != "OK" else "")}
                     for name, tri, bones, ratio, morph, verdict in rows],
            "bad": bad, "total": len(rows),
        })
        print(f"\nJSON 落盘：{a.json}")
    return 1 if bad else 0


# 存放规范闸门（layout）的实现体已外提 `layout_scan.py`（R43-F2：run.py 只留编排层）；
# 判据/词表/扫描/打印全在那边，`_is_model_dir` 仍从模块顶部 re-export。




def _print_topofl_summary():
    """status 末尾的「布线」一节：读 reports/topofl 的基线，**不重跑探针**。

    为什么要读现成：topofl 一件 1.5–8s，134 件约十分钟，塞进 status 会把秒级体检
    拖成十分钟。基线由 `run.py topofl --tree . --json ...` 单独刷新（2026-12-12 首版
    基线 134 件：fail 102 / conditional 9 / na 23 / pass 0）。
    """
    p = Path(__file__).resolve().parent / "reports" / "topofl" / "topofl_baseline.json"
    if not p.is_file():
        return
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    items = doc.get("items") or []
    if not items:
        return
    import collections
    c = collections.Counter(i.get("verdict") for i in items)
    print("\n── 布线（topofl）" + "─" * 38)
    print(f"  基线 {str(doc.get('generated', '?'))[:10]} · {len(items)} 件："
          f"fail {c.get('fail', 0)} / conditional {c.get('conditional pass', 0)} / "
          f"na {c.get('na', 0)} / pass {c.get('pass', 0)}")
    bad = [i for i in sorted(items, key=lambda i: -((i.get("quad") or {}).get("flipped") or 0))
           if ((i.get("quad") or {}).get("flipped") or 0) > 0][:5]
    if bad:
        print("  翻转最多：" + "、".join(
            f"{os.path.basename(i['file'])} {i['quad']['flipped']}面" for i in bad))
    print("  明细：reports/topofl/topofl_baseline.md（刷新：run.py topofl --tree .）")


def cmd_status(a, json_out=_UNSET, write=True) -> int:
    # status 交给下一道 schema 检查的是现算文档，不只是 rc/日志。
    # doctor 整体仍可缓存；单独缓存 status 会让下游退回旧快照。
    return _status_body(a, json_out, write)


def _status_body(a, json_out=_UNSET, write=True) -> int:
    """全树状态刷新（只读，不开 Blender）：阶段指针/版本链/悬空指针/待重生成清单。

    `write=False`：只算不落盘（doctor 默认走这条）。体检是「看」不是「记账」——
    每台机器体检完各写一份 status.json，六仓分治辛苦统一的账又会分叉（R44-F1）。
    """
    global _LAST_STATUS_DOC
    _LAST_STATUS_DOC = None  # 参数错误时不能让 schema 误认上一次扫描的产物
    if json_out is _UNSET:
        json_out = getattr(a, "json", None)
    root = Path(a.path)
    # 分层（2026-12-03）：auto = 仓根有 .invar-only 即按不变量层扫（交付件不在本层、不报红）
    invar = {"invar": True, "full": False}.get(getattr(a, "layer", "auto"))
    if invar is None:
        invar = status_scan.is_invar_layer(root)
    # 绑定根（2026-12-03 分层）：--binding-root 优先，其次环境变量 RIGCHECK_BINDING
    bind_raw = getattr(a, "binding_root", "") or os.environ.get("RIGCHECK_BINDING", "")
    bind_root = Path(bind_raw).expanduser() if bind_raw else None
    if bind_root is not None and not bind_root.is_dir():
        print(f"× --binding-root 不是目录：{bind_root}")
        return 2
    doc = status_scan.scan_tree(root, invar=invar, bind_root=bind_root)
    # 缝判据豁免登记（2026-12-08）：重采样贴图的跨岛不连续是构造性质，判据对它们必然恒红。
    # 单列成 unjudgeable：不记红、也不记合格——免得红条被学会忽略。登记册见 texture_sources.py。
    try:
        import texture_sources as _ts
        doc["unjudgeable"] = _ts.collect()["unjudgeable"]
    except Exception as e:                       # 登记册坏了不该拖垮 status
        doc["unjudgeable"] = []
        print(f"  ⚠ texture_sources 不可用：{type(e).__name__}: {e}")
    _LAST_STATUS_DOC = doc      # status_schema 校验本次完整产物，而非盘上旧快照
    print(status_scan.render(doc))
    if write:                     # doctor（write=False）不打印，免输出膨胀
        _print_topofl_summary()
    if json_out is None:      # 只给人体检路径打；导出 JSON 时保持机器可解析
        # 2026-12-09：本机 Blender 在 ~/opt 但不在 PATH，`which blender` 为空 → 连续五轮
        # 文档写「本机无 Blender」，实际渲染链一直可用。这一行给每次体检一个可核对的答案。
        try:
            import blender_path as _bp
            _exe = _bp.try_find()
        except Exception as e:
            _exe = None
            print(f"  ⚠ blender_path 不可用：{type(e).__name__}: {e}")
        print(f"BLENDER {_exe}" if _exe else
              "BLENDER NOT_FOUND（PATH 与 ~/opt 都没有：设 RIGCHECK_BLENDER 或解压到 ~/opt）")
    if doc.get("unjudgeable"):
        print(f"\n  ⚠ 不可判 {len(doc['unjudgeable'])} 件（贴图重采样 → 缝闸豁免，不记红也不记合格）：")
        for r in doc["unjudgeable"]:
            print(f"     {r['glb'].split('/')[-1]:<44} {r['source']}")
    if not write:
        print("\njson → （未写盘：doctor 只读体检；要刷新加 --write）")
        return 1 if doc["red"] else 0
    # 生产端自检（docs/778）：status 是 68 个消费者的出口，写盘前先过 schema。
    # 只告警不改 rc——rc 语义归「红条」（交付件缺失等），schema 违规是另一件事；
    # doctor/status_schema 会把同一条判成红，所以不会漏。
    try:
        import status_schema
        errs = status_schema.validate(doc)
    except Exception as e:  # schema 自己坏了不该拖垮 status 生成
        errs = [f"（status_schema 不可用：{e}）"]
    if errs:
        print(f"  ⚠ status schema 违规 {len(errs)} 处（生产端自检；doctor 会当红）：")
        for e in errs[:8]:
            print("     " + e)
    dest = Path(json_out) if json_out else REPORTS / "status.json"
    # 临时根（测试夹具 / 一次性排查）不写共享账：把 /tmp/xxx 的树写进 reports/status.json
    # 会让后续所有消费者读到一份假账（2026-12-07 实测：test_regression 被上一轮临时根污染，
    # 账里多出一个「角色」匿名资产，4 条断言假红）。显式 --json 才写。
    rootp = Path(root).resolve()
    canonical_reports = (HERE / "reports").resolve()
    if (json_out is None and Path(dest).parent.resolve() == canonical_reports
            and rootp != ROOT and ROOT not in rootp.parents):
        print(f"\njson → （跳过写盘：扫描根 {root} 在工具仓外；临时树不写共享账，需要就显式 --json）")
        return 1 if doc["red"] else 0
    # 原子替换由 write_json 负责（viewer 的并发读侧不会读到半截 json，R13-F1）
    write_json(dest, doc, indent=1)
    print(f"\njson → {dest}")
    return 1 if doc["red"] else 0


def _die(msg: str):
    """拒绝执行 = rc=2（输入缺 / 用法错 / 前置不满足）。

    为什么不是 `_die("…")`：那个的退出码是 1，与「判定不通过」同码，
    调用方无法区分「没跑成」和「跑了但没过」。docs/801 修过 5 处，这里是 run.py 内的同类收口。
    """
    print(f"× {msg}")
    raise SystemExit(2)

_FONT_CANDIDATES = ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")


def _ui_font(px):
    from PIL import ImageFont
    for fp in _FONT_CANDIDATES:
        if os.path.exists(fp):
            try:
                return ImageFont.truetype(fp, px)
            except OSError:
                continue
    return ImageFont.load_default()


def annotate_cells(png, cells, note=None, pos="bottom"):
    """在图片底边画一条半透明 caption 条；不改画布尺寸、不改主体像素。

    cells: [(text, x0_frac, x1_frac)] —— 分格标题；note: 右下角一行补充读数。
    Blender 解释器没有 PIL，所以这一步只能在 run.py（系统 python）里做；
    写完后同步 manifest 的 sha/pix/bytes，否则 shot_audit 会判「图被改过但清单没更新」。
    """
    png = Path(png)
    if not png.is_file():
        return False
    try:
        from PIL import Image, ImageDraw
    except ModuleNotFoundError:
        return False
    im = Image.open(png).convert("RGB")
    w, h = im.size
    d = ImageDraw.Draw(im)
    f = _ui_font(max(16, min(30, int(h * 0.022))))
    # 不铺黑条：铺条会压住脚/裙摆。分格标题画在每格左下的空白背景上，颜色按底色反推。
    bg = im.getpixel((3, h - 4))
    dark_bg = sum(bg[:3]) < 300
    fg = (235, 238, 242) if dark_bg else (38, 42, 48)
    y = max(8, int(h * 0.012)) if pos == "top" else h - max(30, int(h * 0.034))
    stroke = (0, 0, 0) if not dark_bg else (245, 245, 245)
    for text, x0, x1 in cells:
        tx = int(w * x0) + 10
        if pos == "top":
            tw = d.textlength(text, font=f)
            d.rectangle([tx - 4, max(2, y - 6), tx + tw + 4, y + int(f.size * 1.3)],
                        fill=(0, 0, 0))
            d.text((tx, y), text, fill=(240, 242, 245), font=f)
        else:
            d.text((tx, y), text, fill=fg, font=f, stroke_width=2, stroke_fill=stroke)
    if note:
        tw = d.textlength(note, font=f)
        if pos == "top":
            # 顶栏常压住头发/衣领：只给文字本身垫一块半透明底，不全宽铺条
            d.rectangle([w - tw - 18, max(2, y - 6), w - 4, y + int(f.size * 1.3)],
                        fill=(0, 0, 0))
            d.text((w - tw - 10, y), note, fill=(240, 242, 245), font=f, stroke_width=0)
        else:
            d.text((w - tw - 10, y), note, fill=fg, font=f,
                   stroke_width=2, stroke_fill=stroke)
    im.save(png)

    man = png.parent / "manifest.json"
    if man.is_file():
        import shotlib as _S
        doc = json.loads(man.read_text(encoding="utf-8"))
        hit = False
        for e in doc.get("entries", []):
            if e.get("file") == png.name:
                e["sha"] = _S.file_sha(str(png), 16)
                e["pix"] = _S.pixel_sha(str(png))
                e["bytes"] = png.stat().st_size
                hit = True
        if hit:
            man.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    return True


def find_blender() -> str:
    """资产命令与 devcheck 用同一选择器，进入 Blender 前拒绝旧版本。"""
    exe, why = blender_path.asset_runtime()
    if not exe:
        _die(why)
    return exe


def run(cmd: list[str], label: str, keep=None, verbose=False, env=None) -> subprocess.CompletedProcess:
    t0 = time.time()
    penv = None
    if env:
        import os as _os
        penv = dict(_os.environ)
        penv.update({str(k): str(v) for k, v in env.items()})
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=penv)
    print(f"  [{label}] {time.time() - t0:5.1f}s  exit={p.returncode}")
    shown = 0
    if verbose:
        for ln in p.stdout.splitlines():
            print("    " + ln.rstrip())
    elif keep:
        for ln in p.stdout.splitlines():
            s = ln.rstrip()
            if s and any(k in s for k in keep):
                print("    " + s.strip())
                shown += 1
                if shown >= 14:
                    break
    # R8-F3：keep 是「人读 print 文案」当机器摘要用。探针改措辞 → 摘要静默吞成 0 行，
    # 这里至少喊一声；根治靠 R8-F2 的 JSON 通道，DIGEST 是过渡。
    # R38-F38：不再要求 rc==0——探针判 FAIL（rc=1）恰恰是最该让人看的场合，
    # 原条件把「措辞失效 + 判定不合格」同时发生的告警整个吞掉。
    if keep and not verbose and shown == 0 and p.stdout.strip():
        print("    注意： keep 关键词 0 命中但 stdout 非空——探针文案可能改了（DIGEST 需同步）")
    if p.returncode not in (0, 1):
        tail = (p.stderr or p.stdout).strip().splitlines()[-6:]
        print("    注意： " + "\n    注意： ".join(tail))
    return p


def run_py(script: str, args=(), label=None, verbose=False):
    """Python 脚本族公共执行器（147 B1：此前 [sys.executable, HERE/_script(x)] 样板 5 处散抄）。"""
    cmd = [sys.executable, str(HERE / _script(script))] + [str(x) for x in args]
    return run(cmd, label or script, verbose=verbose)


def _gate(name: str, a, fn) -> int:
    """读类闸门的统一入口：六仓工作树没动就复用上次判词（--no-cache 强制重跑）。

    2026-12-09（D9）：**允许嵌套命中**。原实现用 `_IN_GATE` 把 doctor 内部分项
    （docslint/toollint/table）一律挡在缓存外，理由是「同一份判词被缓存两次、命中顺序会乱」——
    实测代价是同一个人提交前 `guard` 再 `doctor` 会把 docslint(~31s)/toollint(~43s)/table(~31s)
    再全跑一遍（D9 的 35s 重叠就是这么来的）。缓存键是「闸门名 + 该闸门读的那几个仓的指纹」
    （`gate_cache.GATE_SCOPE`），同名同树 → 判词必然相同；内层写一份、外层整段再写一份，
    只是多占几个 KB，换来的是第二次命令直接命中。深度只用于「同名自嵌套」防死循环。
    """
    if getattr(a, "no_cache", False) or getattr(a, "fix", False):
        return fn()          # --fix 会改盘：判词是「改完的」，缓存它等于缓存状态变化
    p = getattr(a, "path", None)
    if p:
        # 缓存键只有「闸门名 + 仓指纹」，不含 --path：非默认根直跑，免得两个根串味
        try:
            if Path(p).resolve() != HERE.parent:
                return fn()
        except OSError:
            return fn()
    return gate_cache.cached(name, fn)


def run_blender(script: str, args=(), blend=None, keep=_UNSET, label=None, verbose=False, env=None):
    """Blender -b 脚本族公共执行器（147 B1：此前 [find_blender(), "-b", …] 样板 4 处散抄）。

    blend=None = 无场景启动（脚本自己 open_mainfile）；keep 缺省取 DIGEST[script]，
    显式传 None = 不按关键词摘要（全靠 run 的 rc/stderr 通道）。
    """
    # 12-06：Blender 的 `--python` 脚本抛未捕获异常时，进程默认仍 exit 0——
    # 「脚本崩了但 rc=0」是假绿里最贵的一类（raw 第一跑就撞上：bone_extent 空场景 IndexError → rc=0）。
    # `--python-exit-code` 让异常改报 2；脚本自己 sys.exit(1) 表判定失败的不受影响。
    cmd = [find_blender(), "-b"]
    if blend:
        cmd += [str(blend)]          # 必须紧跟 -b：写成 "-b --python-exit-code 2 x.blend"
    cmd += ["--python-exit-code", "2",  # 会让 Blender 认不出场景文件，静默起空场景（12-06 实测）
            "--python", str(HERE / script)]
    if args:
        cmd += ["--"] + [str(x) for x in args]
    if keep is _UNSET:
        keep = DIGEST.get(script)
    return run(cmd, label or script, keep=keep, verbose=verbose, env=env)


def in_blender(blend: str, script: str, args: list[str] | None = None, verbose=False):
    """旧接口（147 B1 起委托 run_blender，签名不变）。"""
    return run_blender(script, args=args or [], blend=blend, verbose=verbose)


def _crash(step: str, p, rep=None) -> bool:
    """R21-F4 崩溃护栏公共判据（147 B1：deliver 4 段逐字护栏收敛）。
    rc≥2 或报告缺失 = 崩溃（脚本抛异常时子进程可能仍以 0/1 退出，
    「文件没产出」才是崩溃的可靠判据）。返回 True = 本轮无读数。"""
    if p.returncode < 2 and (rep is None or rep.exists()):
        return False
    extra = f"，报告{'在' if rep.exists() else '缺失'}" if rep is not None else ""
    print(f"  注意： {step}崩溃（rc={p.returncode}{extra}）——本轮无读数，不固化，退出码 2")
    return True


def parse_bind_records(recs: list[dict]) -> tuple[str, list[str]]:
    """check_bind.py --out 的 JSON → manifest 的 (verdict, notes) —— 绑定判据的唯一通道。

    R8-F2 开 JSON 通道，R31-F1 删掉旧的 stdout 正则回退：两份同构判据并存时，
    探针改文案只会让回退那份静默漂移，不会让它报错。
    """
    notes, verdict = [], "ok"
    for r in recs or []:
        name = str(r.get("mesh") or "?")
        verts = int(r.get("verts") or 0)
        weighted = int(r.get("weighted") or 0)
        status = str(r.get("status") or "")
        if status.startswith("SKIP"):
            notes.append(f"{name}: 跳过（场景道具，{verts} 顶点无顶点组）")
            continue
        notes.append(f"{name}: weighted {weighted}/{verts} {status}")
        if status == "NO_VGROUPS" or weighted < verts:
            verdict = "no-weights" if verdict == "ok" else verdict
        elif status in {"NO_ARMATURE_MODIFIER", "MODIFIER_TARGET_MISSING"}:
            verdict = "no-modifier" if verdict == "ok" else verdict
        elif status == "VGROUP_NAMES_NOT_BONES":
            verdict = "names-mismatch" if verdict == "ok" else verdict
    if not recs:
        return "-", ["未解析到网格记录"]
    return verdict, notes


def summarise_gate(path: Path) -> tuple[str, int, int]:
    recs = json.loads(path.read_text(encoding="utf-8")).get("records", [])
    # R17 素材分区：glb_gate 目录模式会把生成源件标 counted=False——
    # 结构闸门判定只数交付区，素材读数仍在 records 里可查（看素材就指单件跑或 --all）。
    judged = [r for r in recs if r.get("counted", True)]
    fails = [r for r in judged if r.get("verdict") == "FAIL"]
    for r in fails:
        codes = "; ".join(f["code"] for f in r.get("findings", []) if f.get("level") == "FAIL")
        print(f"    FAIL {Path(r['file']).name}: {codes}")
    n_src = len(recs) - len(judged)
    if n_src:
        src_fail = sum(1 for r in recs if not r.get("counted", True) and r.get("verdict") == "FAIL")
        print(f"    素材 {n_src} 条不计判定（其中 FAIL {src_fail}）：生成源件读数见 gate.json records")
    return ("FAIL" if fails else "PASS"), len(judged) - len(fails), len(fails)


def cmd_hooks(a) -> int:
    """六仓 pre-commit 闸体检（ADR-009 §二十.224）：进库 ≠ 生效。

    core.hooksPath 是本地配置、不进 git，所以"hook 已提交"这件事在别人克隆上等于不存在。
    本命令把四件事读成一个状态（版本化 hook 存在/执行位/hooksPath 指向/实际生效来源），
    `--fix` 负责把 hooksPath 设成 `.githooks` 并补执行位——修完**重读**再报，不拿修前状态当结论。
    """
    import hooks_guard as hg
    root = Path(a.root).resolve() if a.root else ROOT
    rows = hg.survey(str(root), do_fix=a.fix)
    print(f"\n== pre-commit 生效体检 {root} ==")
    rc = hg.report(rows)
    if a.fix:
        n = len([r for r in rows if r.get("fixed")])
        print(f"  已修 {n} 个仓（hooksPath=core.hooksPath→.githooks / 补执行位）")
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps({"root": str(root), "rows": rows}, ensure_ascii=False, indent=1),
                               encoding="utf-8")
        print(f"  → {a.out}")
    return rc


def cmd_gate(a) -> int:
    # 根级冻结（`218`）：默认读数落 legacy/，别再往 reports/ 根级丢散件（toollint 会红）
    out = Path(a.out) if a.out else REPORTS / "legacy" / "gate.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    # 147 A3：与 cmd_deliver 同款的 R21-F4 护栏——开跑前删旧报告（崩溃 = 不产出新文件，
    # 旧读数不得顶替本轮），rc≥2 或报告缺失一律按崩溃处理（脚本抛异常时子进程可能以
    # 0/1 退出，「文件没产出」才是崩溃的可靠判据）。独立跑 gate 曾无此护栏：本轮崩溃
    # 时读到上一轮 gate.json 照常给 PASS/FAIL，文件缺失则裸 FileNotFoundError（rc=1）。
    try:
        out.unlink()
    except FileNotFoundError:
        pass
    p = run_py("glb_gate", [a.path, "--out", str(out), "--quiet"], verbose=a.verbose)
    if _crash("结构闸门", p, out):
        return 2
    verdict, ok, bad = summarise_gate(out)
    print(f"  结构闸门 {verdict}：PASS {ok} / FAIL {bad}  → {out}")
    rc = 1 if bad else 0
    # 可选的形态键探针：结构闸门管不到 morph（丢 target / 默认权重非 0 都会静默退化成"点了没反应"），
    # 交付时并联跑一遍。不传 --morph-expect 就完全不影响老资产的老闸门行为。
    if a.morph_expect:
        from glb.glb_morph_peek import probe_morphs, parse_expect, GlbError
        try:
            mr = probe_morphs(a.path, parse_expect(a.morph_expect))
        except (GlbError, ValueError) as e:
            print(f"  形态键探针 用法错误：{e}", file=sys.stderr)
            return 2
        mout = out.with_name(out.stem + "_morph.json")
        mout.write_text(json.dumps(mr, ensure_ascii=False, indent=1), encoding="utf-8")
        nf = len([f for f in mr["findings"] if f["level"] == "FAIL"])
        nw = len([f for f in mr["findings"] if f["level"] == "WARN"])
        for f in mr["findings"]:
            print(f"  {f['level']:<4} {f['code']:<22} {f['mesh']}: {f['msg']}")
        print(f"  形态键探针 {mr['verdict']}：FAIL {nf} / WARN {nw}  → {mout}")
        if nf:
            rc = 1
    return rc


def cmd_morph(a) -> int:
    """形态键探针：把"点了没反应"这类退化挡在命令行上，不进结构闸门（morph 不属于绑定结构）。"""
    from glb.glb_morph_peek import probe_morphs, parse_expect, GlbError, REV
    path = Path(a.path)
    if not path.exists() or path.is_dir() or path.suffix.lower() != ".glb":
        print(f"用法错误：morph 只接受存在的单个 .glb，收到 {path}", file=sys.stderr)
        return 2
    try:
        r = probe_morphs(path, parse_expect(a.expect))
    except (GlbError, ValueError) as e:
        print(f"用法错误：{e}", file=sys.stderr)
        return 2
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"== 形态键探针 {path.name} (rev {REV}) ==")
    for row in r["rows"]:
        if row["targets"]:
            print(f"  {row['name']:<14} prims={row['prims']:<3} keys={row['keys']}")
    for f in r["findings"]:
        print(f"  {f['level']:<4} {f['code']:<22} {f['mesh']}: {f['msg']}")
    nf = len([f for f in r["findings"] if f["level"] == "FAIL"])
    nw = len([f for f in r["findings"] if f["level"] == "WARN"])
    print(f"  判读 {r['verdict']}（FAIL {nf} / WARN {nw}）")
    return 1 if nf else 0


def _unpack_meshopt(path: Path) -> Path:
    """把 meshopt 压缩的 glb 归一化成 `<stem>_plain.glb`（调 glb_unpack.py）。"""
    import subprocess
    import blender_path
    dst = path.with_name(path.stem + "_plain.glb")
    if dst.exists() and dst.stat().st_mtime >= path.stat().st_mtime:
        return dst
    exe = blender_path.try_find()
    if not exe:
        raise RuntimeError("找不到 Blender，无法解 meshopt；请设 RIGCHECK_BLENDER")
    script = Path(__file__).resolve().parent / "glb" / "glb_unpack.py"
    r = subprocess.run([str(exe), "-b", "--python", str(script), "--",
                        "--in", str(path), "--out", str(dst)],
                       capture_output=True, text=True)
    if r.returncode != 0 or not dst.exists():
        raise RuntimeError(f"glb_unpack 失败：{(r.stdout + r.stderr)[-400:]}")
    print(f"UNPACK {path.name} → {dst.name}（meshopt 已解码，后续探针读这个）")
    return dst


def cmd_unpack(a) -> int:
    """meshopt/draco 压缩 glb → 纯字节可读 glb（下游渲染器兼容 + 探针可读）。"""
    path = Path(a.path)
    if not path.is_file() or path.suffix.lower() != ".glb":
        print(f"用法错误：unpack 只接受存在的单个 .glb，收到 {path}", file=sys.stderr)
        return 2
    import glbchunk
    js, _ = None, None
    try:
        js, _ = glbchunk.load(path)
    except glbchunk.MeshoptCompressed:
        pass
    if js is not None:
        print(f"NOOP {path.name} 本来就是无压缩 glb（{path.stat().st_size} B）")
        return 0
    dst = Path(a.out) if a.out else path.with_name(path.stem + "_plain.glb")
    try:
        import subprocess
        import blender_path
        exe = blender_path.try_find()
        if not exe:
            print("× 找不到 Blender（设 RIGCHECK_BLENDER 后再试）", file=sys.stderr)
            return 2
        script = Path(__file__).resolve().parent / "glb" / "glb_unpack.py"
        r = subprocess.run([str(exe), "-b", "--python", str(script), "--",
                            "--in", str(path), "--out", str(dst)],
                           capture_output=True, text=True)
        if r.returncode != 0 or not dst.exists():
            print(f"× glb_unpack 失败：{(r.stdout + r.stderr)[-400:]}", file=sys.stderr)
            return 1
    except Exception as e:  # noqa: BLE001
        print(f"× {e}", file=sys.stderr)
        return 2
    print(f"UNPACK OK {dst} ({dst.stat().st_size} B)")
    return 0


def _resolve_script(name: str):
    """按名找脚本：先根，再已分层子包（2026-12-12 大统一把 weight/skirt/part/split 搬进了包目录，
    根级名字作废；调用点保持旧名，这里做一层解析，避免再出现「文件找不到」式的静默断链）。"""
    base = Path(__file__).resolve().parent
    cand = base / name
    if cand.is_file():
        return cand
    for sub in ("weight", "skirt", "part", "split", "shell", "bone", "bind", "check", "shot"):
        cand = base / sub / name
        if cand.is_file():
            return cand
    return base / name


def cmd_bindchain(a) -> int:
    """无骨架绑定链：一次跑完 重绑权重 → 裙骨 → torso 空间平滑 → 双闸。

    为什么要有（ADR-009 §十二）：这条链的每一步都有「顺序不能反」的理由——
    `weight_rebind --rebuild` 必须在拆件+间隙之后（它按件白名单重算距离权重）；
    裙骨必须在权重重绑之后（否则会被 rebuild 覆盖掉）；`weight_spatial` 必须在裙骨之后
    （裙骨会新加大腿/裙链权重，先平滑会把它们抹平）；双闸放最后，任何一步改了权重都重判。
    手工三步容易漏掉第三步（card1 实测漏掉时 G6t 5.65× 判 FAIL）。
    """
    src = Path(getattr(a, "src", "."))
    if not src.is_file() or src.suffix.lower() != ".blend":
        print(f"用法错误：bindchain 只接受存在的单个 .blend，收到 {src}", file=sys.stderr)
        return 2
    dst = Path(a.out) if getattr(a, "out", None) else src.with_name(src.stem + "_chain.blend")
    w1 = dst.with_name(dst.stem + "_w.blend")
    w2 = dst.with_name(dst.stem + "_skirt.blend")
    import subprocess
    import blender_path
    exe = blender_path.try_find()
    if not exe:
        print("× 找不到 Blender（设 RIGCHECK_BLENDER 后再试）", file=sys.stderr)
        return 2

    def step(script, src_blend, out_blend, args, tag):
        r = subprocess.run([str(exe), "-b", str(src_blend), "--python-exit-code", "2",
                            "--python", str(_resolve_script(script)), "--", *args],
                           capture_output=True, text=True)
        if r.returncode != 0 or not Path(out_blend).exists():
            print(f"× {tag} 失败：{(r.stdout + r.stderr)[-500:]}", file=sys.stderr)
            return False
        print(f"CHAIN {tag} OK → {Path(out_blend).name}")
        return True

    kw = str(getattr(a, "keep_weights", "auto") or "auto").lower()
    keep = kw in ("on", "1", "true", "yes")
    if kw == "auto":
        # 先探源：覆盖率（有权重口径）+ 是否绑骨。只探不落盘。
        try:
            import subprocess as _sp
            pr = _sp.run([str(exe), "-b", str(src), "--python",
                          str(_resolve_script("weight_rebind.py")),
                          "--", "--probe"], capture_output=True, text=True)
            line = [ln for ln in (pr.stdout or "").splitlines() if ln.startswith("PROBE ")]
            cov = 0.0
            armg = 0
            if line:
                kv = dict(tok.split("=") for tok in line[-1].split()[1:] if "=" in tok)
                cov = float(kv.get("cov", 0) or 0)
                armg = int(kv.get("arm_groups", 0) or 0)
            keep = (cov >= 0.99 and armg > 0)
            print("CHAIN probe 覆盖 %.1f%% 臂组 %d → %s"
                  % (100 * cov, armg, "KEEP 源权重" if keep else "REBUILD"))
        except Exception as _e:
            print("CHAIN probe 失败（%s）→ 按 rebuild 走" % str(_e)[:80], file=sys.stderr)
            keep = False
    if keep:
        # ADR §二十.29：源资产自带完整 DEF 权重时，rebuild 是从零投影，会把美术的
        # 平滑过渡换成硬分配（matsuri 实测 G6 1.76→3.18、臂骨被摘）。这里只盖章不重算。
        wr_args = ["--keep", "--out", str(w1)]
    else:
        wr_args = ["--rebuild", "--k", "4", "--power", "4", "--out", str(w1)]
    sm = int(getattr(a, "smooth", 0) or 0)
    if sm:
        wr_args += ["--smooth", str(sm)]   # 件内 Laplacian：抹 top-k 截断翻面（ADR §二十.12）
    fb = str(getattr(a, "fold_bbones", "") or "")
    if fb:
        wr_args += ["--fold-bbones", fb]   # 件级/资产级折段声明（ADR §二十.13/§二十.14）
    # 默认链（R8 切换）：角色驱动 + 清单覆盖层自动生效。
    # --no-roles 关角色，--no-manifest 关清单；两者都给 = 回到旧件名表。
    if not getattr(a, "no_roles", False):
        wr_args.insert(1, "--roles")      # 角色驱动白名单（ADR §十八）
    man = str(getattr(a, "manifest", "") or "")
    if not man and not getattr(a, "no_manifest", False):
        cand = sorted(Path(w1).parent.glob("breadth_*.json"))
        man = str(Path(w1).parent) if cand else ""
    semantic = getattr(a, "semantic_rig", False)
    if semantic and (keep or man or getattr(a, "no_roles", False)):
        print("--semantic-rig 需要重绑与角色推断，且不能与旧宽窄清单混用", file=sys.stderr)
        return 2
    if man:
        wr_args += ["--manifest", man]   # 件级宽窄清单（覆盖层，缺省回退窄基底）
    if semantic:
        wr_args += ["--semantic-rig"]
    trace = getattr(a, "weight_trace", False) or semantic
    if trace and not keep:
        wr_args += ["--trace", str(dst.with_suffix(".weights.json"))]
    if not step("weight_rebind.py", src, w1, wr_args, "weights"):
        return 1
    skirt_args = ["--out", str(w2), "--lock", "0.12", "--follow", str(a.follow),
                  "--spatial", "0.035", "--smooth", "2"]
    if semantic:
        skirt_args += ["--strict-weight-budget"]
    if not step("skirt_rig.py", w1, w2, skirt_args, "skirt"):
        return 1
    torso = ("DEF-spine.001,DEF-spine.002,DEF-spine.003,DEF-spine.004,"
             "DEF-spine.005,DEF-breast.L,DEF-pelvis.L")
    if not step("weight_spatial.py", w2, dst,
                ["--part", "cloth_top", "--bones", torso,
                 "--radius", str(a.torso_radius), "--iters", str(a.torso_iters), "--out", str(dst)], "torso"):
        return 1

    # 拆件步骤（ADR §二十.33/34）：单壳资产 partsplit 只会出 1 件 → G1 恒 100% FAIL。
    # auto = 先试 zonesplit（自带「最大壳 ≥50%」守卫），被守卫挡回再走 partsplit --merge-zones。
    split_mode = str(getattr(a, "split", "none") or "none").lower()
    gate_target = dst
    if split_mode in ("auto", "zones", "shells"):
        def try_split(script, out, extra):
            r = subprocess.run([str(exe), "-b", str(dst), "--python",
                                str(_resolve_script(script)), "--",
                                "--out", str(out), *extra],
                               capture_output=True, text=True)
            return r.returncode == 0 and Path(out).exists(), r.returncode, (r.stdout + r.stderr)

        sp_out = dst.with_name(dst.stem + "_split.blend")
        sp_json = dst.with_name(dst.stem + "_parts.json")
        made = False
        if split_mode in ("auto", "zones"):
            ok, rc, log = try_split("zone_split.py", sp_out, ["--json", str(sp_json)])
            if ok:
                print(f"CHAIN split zones → {sp_out.name}")
                made = True
            elif split_mode == "zones" or rc != 2:
                print("× split(zones) 失败：%s" % log[-400:], file=sys.stderr)
                return 1
            else:
                print("CHAIN split zones 被单壳守卫挡回（%s）→ 退回按壳拆"
                      % [ln for ln in log.splitlines() if "NO_SINGLE_SHELL" in ln][-1:])
        if not made:
            ok, _rc, log = try_split("part_split.py", sp_out, ["--merge-zones", "--json", str(sp_json)])
            if not ok:
                print("× split(shells) 失败：%s" % log[-400:], file=sys.stderr)
                return 1
            print(f"CHAIN split shells → {sp_out.name}")
        gate_target = sp_out
    static_rc = 0
    if trace:
        for label, blend in (("weights", w1), ("skirt", w2), ("final", gate_target)):
            evidence = dst.with_suffix(f".{label}.contract.json")
            r = subprocess.run([str(exe), "-b", str(blend), "--python-exit-code", "2",
                                "--python", str(_resolve_script("weight_rebind.py")), "--",
                                "--audit-contract", str(evidence)], capture_output=True, text=True)
            if r.returncode or not evidence.is_file():
                print(f"× {label} 权重审计失败：{(r.stdout + r.stderr)[-500:]}", file=sys.stderr)
                return 1
            if semantic and label == "final":
                import json
                parts = json.loads(evidence.read_text(encoding="utf-8"))["parts"]
                bad = [name for name, row in parts.items()
                       if any(row[key] for key in ("zero", "off_sum", "over_limit", "illegal", "invalid_values"))]
                if not parts or bad:
                    static_rc = 1
                    print(f"CHAIN CONTRACT_FAIL parts={len(parts)} failed={len(bad)} {bad[:8]}")
    if static_rc:
        print(f"CHAIN candidate {gate_target}")
    else:
        print(f"CHAIN OK {gate_target}")
    if str(a.gate) not in ("0", "false", "no"):
        import sys as _sys
        gate_args = [_sys.executable, str(Path(__file__).resolve().parent / "run.py"),
                     "bindgate", "--blend", str(gate_target)]
        if getattr(a, "union", None) is not None:
            gate_args += ["--union", str(a.union)]
        if getattr(a, "torso_classes", None):
            gate_args += ["--torso-classes", str(a.torso_classes)]
        sm = str(getattr(a, "section_matrix", "auto") or "auto")
        # 关闭矩阵只影响附图，判词与 JSON 证据仍须保留。
        if sm != "auto":
            gate_args += ["--section-matrix", sm]
        gate_args += ["--json", str(gate_target.with_name(gate_target.stem + ".gate.json"))]
        return subprocess.run(gate_args).returncode or static_rc
    return static_rc


def cmd_eyeprobe(a) -> int:
    """眼部 UV 岛准入探针：眼睛是独立件/独立岛，还是画在脸贴图上的像素（docs/778）。"""
    import eye_island_probe as eip
    import glbchunk
    from glbchunk import MeshoptCompressed as glbchunk_meshopt
    path = Path(a.path)
    if not path.is_file() or path.suffix.lower() != ".glb":
        print(f"用法错误：eyeprobe 只接受存在的单个 .glb，收到 {path}", file=sys.stderr)
        return 2
    try:
        r = eip.probe(path)
    except glbchunk_meshopt as e:
        print(f"! {e}")
        path = _unpack_meshopt(path)
        r = eip.probe(path)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"== 眼部 UV 岛探针 {path.name} (rev {eip.REV}) ==")
    for row in r["readings"]:
        if row.get("kind") != "band":
            continue
        print(f"  头部件 {row['name']}（{row['picked_by']}；眼带 Y {row['eye_band']}）")
        print("  眼带内各件占比：" + "、".join(f"{p['name']} {p['share']:.0%}"
                                        for p in row["parts_in_band"][:4]))
        if "face_eye_uv_span" in row:
            print(f"  脸件眼带 UV 跨度 {row['face_eye_uv_span']}（摊满 0–1 = 画在 atlas 上）")
    for f in r["findings"]:
        print(f"  {f['level']:<4} {f['code']:<24} {f['msg']}")
    print(f"  判读 {r['verdict']}")
    if a.strict and r["verdict"] == "EYE_PAINTED_NO_ISLAND":
        return 2
    return 0


def cmd_spring(a) -> int:
    """VRM SpringBone 探针（docs/1114）：纯 Python 解析 humanoid/链节/collider；--run 调 node 无头测垂落/超调/收敛。"""
    import spring_probe as sp
    path = Path(a.path)
    if not path.is_file() or path.suffix.lower() not in (".glb", ".vrm"):
        print(f"用法错误：spring 只接受存在的单个 .glb/.vrm，收到 {path}", file=sys.stderr)
        return 2
    try:
        report = sp.build_report(
            path, run=a.run, tip=a.tip, drive_bone=a.drive_bone,
            static_frames=a.static_frames, step_frames=a.step_frames,
            step_deg=a.step_deg, dt=a.dt,
            node_modules=a.node_modules or None, verbose=a.verbose,
        )
    except sp.SpringProbeError as e:
        print(f"× {e}", file=sys.stderr)
        return 1 if a.run else 2
    out = a.json or a.out
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"== SpringBone 探针 {path.name} (rev {sp.REV}) ==")
    sp._print_parse(report)
    if a.run:
        sp._print_runtime(report)
        if out:
            print(f"  读数 → {out}")
    elif out:
        print(f"  解析读数 → {out}")
    return 0


def cmd_springinject(a) -> int:
    """给 VRM 补 VRMC_springBone（ADR 二十.208）：发链拓扑反推 + 逐节参数 + 回读自检。"""
    import spring_inject as si
    return si.main([a.src, a.dst, "--preset", a.preset])


def cmd_coverage_lian(a) -> int:
    """交付声明→判据→状态 的覆盖表（实测/构建记录/无判据 三分，GAP 显式列出）。"""
    args = [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "coverage_lian.py")]
    if a.blend:
        args.append(a.blend)
    if a.no_pose:
        args.append("--no-pose")
    if a.strict:
        args.append("--strict")
    return subprocess.run(args).returncode


def cmd_rebuild_lian(a) -> int:
    """莲（LIN）：建裙骨 → 注弹簧 → 一步闸 → 可选原子安装。

    为什么要有（2026-12-11）：重建是三条命令 + 四个环境变量，漏一个 `COL_R` 就是「发静止 124mm 炸毛」，
    而产物看着还挺正常。把顺序、env、判据、安装全部收进一条命令，人只决定 --install 与否。

    隔离：整个重建在临时目录里做（先拷 base），全程不碰目标目录；只有闸 PASS 且 --install 时
    才做「备份 → .tmp → os.replace」，避免并行会话在中间把件换掉（本轮已发生两次）。
    """
    import shutil
    import tempfile
    import time

    import blender_path
    blender = blender_path.find()
    base = a.base
    if not os.path.exists(base):
        print("REBUILD REFUSED 找不到 base: %s" % base)
        return 2
    here = os.path.dirname(os.path.abspath(__file__))
    out_dir = a.out or tempfile.mkdtemp(prefix="rebuild_lian_")
    os.makedirs(out_dir, exist_ok=True)
    work = os.path.join(out_dir, "chain")
    os.makedirs(work, exist_ok=True)
    base_local = os.path.join(work, "base.blend")
    shutil.copy2(base, base_local)

    t0 = time.time()

    def run(args, env=None):
        e = dict(os.environ)
        if env:
            e.update(env)
        r = subprocess.run(args, capture_output=True, text=True, env=e)
        if r.returncode != 0:
            print("REBUILD STEP FAIL rc=%d: %s" % (r.returncode, " ".join(args[:5])))
            print((r.stdout + r.stderr)[-1200:])
        return r.returncode

    skirt = [blender, "-b", "--python-exit-code", "1", base_local, "--factory-startup", "-P", str(_resolve_script("skirt_rig.py")),
             "--", "--out", os.path.join(work, "chain.blend"),
             "--part", "tripo_part_7,tripo_part_4@0.535",
             "--ring-part", "tripo_part_7", "--ring-pct", "10",
             "--chains", "8", "--segs", "3", "--follow", str(a.follow),
             "--lock", str(a.lock), "--spatial", "0.035", "--smooth", "2",
             "--detach", "0.535,0.62"]
    if run(skirt) != 0:
        return 1
    t_build = time.time()

    # 法线卫生：**默认不开**。2026-12-11 实测矩阵（cavity×法线，4 组同机位）：
    #   暗像素 6.61 / 6.15 / 6.59 / 6.18% —— 修法线只换来 0.4pt，与暗斑无关；
    #   暗斑是发卡层之间的缝 + 内侧无光（EEVEE 双面渲染下只剩细缝）。
    # 留着开关是为了将来换件复测，不要默认翻面（翻错整张卡在引擎里更糟）。
    t_hyg = t_build
    if a.normals_fix:
        hyg = [sys.executable, os.path.join(here, "mesh", "mesh_hygiene.py"),
               os.path.join(work, "chain.blend"), "--fix", "--inplace"]
        if run(hyg) != 0:
            return 1
        t_hyg = time.time()

    # 发件权重场：0/1 硬权重会让相邻卡撕开 30mm 的缝（实测 8974 对里 16.3% 超 3mm）。
    # 必须在导出前改，否则 .vrm 里还是硬权重。默认开：缝 p99 30→0.07mm，垂落 32.9→32.6mm 不变。
    chain_in = os.path.join(work, "chain.blend")
    if not a.no_hair_field:
        wf_out = os.path.join(work, "chain_wf.blend")
        wf = [sys.executable, str(registry.find_script(here, "hair_weight_field.py")), chain_in, "--out", wf_out]
        if run(wf) != 0:
            return 1
        chain_in = wf_out
    t_wf = time.time()

    spring = [blender, "-b", "--python-exit-code", "1", "--factory-startup", "-P", os.path.join(here, "hair_spring.py"),
              "--", chain_in, os.path.join(work, "LIN_rigged.vrm")]
    env = {"COL_R": "0.050,0.075,0.070",        # 漏了就是发静止 124mm 炸毛（ADR 二十.217）
           "SKIRT_COL": "0" if not a.skirt_collider else "1",
           "SKIRT_HIT": "0.02", "SAVE_BLEND": "1", "COLLIDERS": "1"}
    if a.skirt_collider:
        env.update({"SKIRT_COL_R": str(a.skirt_collider_r), "SKIRT_COL_TAIL": "0.40",
                    "SKIRT_COL_CALF": "1", "SKIRT_COL_CALF_R": "0.10"})
    if run(spring, env) != 0:
        return 1
    t_spring = time.time()

    gate = [sys.executable, os.path.join(here, "postbuild_gate.py"),
            os.path.join(work, "LIN_rigged_spring.blend"), "--quiet"]
    rc = subprocess.run(gate, capture_output=True, text=True).returncode
    t_gate = time.time()
    print("REBUILD timing  建裙 %.1fs  法线 %.1fs  权重场 %.1fs  注弹簧 %.1fs  闸 %.1fs  合计 %.1fs"
          % (t_build - t0, t_hyg - t_build, t_wf - t_hyg, t_spring - t_wf, t_gate - t_spring, t_gate - t0))
    if rc != 0:
        print("REBUILD FAIL 闸没通过（rc=%d），产物留在 %s，未安装" % (rc, work))
        return 1

    if not a.install:
        print("REBUILD PASS 产物在 %s（未安装，加 --install 落到 %s）" % (work, a.dest))
        return 0

    dest = a.dest
    os.makedirs(dest, exist_ok=True)
    for src_name, dst_name in ((os.path.join(work, "LIN_rigged.vrm"), "LIN_rigged.vrm"),
                               (os.path.join(work, "LIN_rigged_spring.blend"), "LIN_rigged_spring.blend")):
        dst = os.path.join(dest, dst_name)
        if os.path.exists(dst) and not a.force:
            print("REBUILD REFUSED %s 已存在（加 --force 覆盖，会先备份到 _work/prev_<时间戳>）" % dst)
            return 2
        if os.path.exists(dst):
            bak = os.path.join(dest, "_work", "prev_%s" % time.strftime("%Y%m%d_%H%M%S"))
            os.makedirs(bak, exist_ok=True)
            shutil.copy2(dst, bak)
        # 临时名带 pid + 纳秒：定值 ".tmp" 在两个会话同时 rebuild 同一个目标时互踩，
        # 而且踩出来的现象是「装上去的是别人的件」，不是报错（规则 atomic-tmp）。
        tmp = "%s.tmp.%d.%d" % (dst, os.getpid(), time.time_ns())
        try:
            shutil.copy2(src_name, tmp)
            os.replace(tmp, dst)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)      # 复制到一半失败时别留垃圾件，免得下次被当成"已存在"
        print("REBUILD INSTALLED %s" % dst)
    print("REBUILD PASS 已安装到 %s（用时 %.1fs）" % (dest, time.time() - t0))
    return 0


def cmd_texture(a) -> int:
    """贴图/材质结构检查（docs/210 第一刀）：PBR 槽位齐不齐 / 外链闭合 / 尺寸·2的幂·材质数。

    退出码三档（R38-F39：原先「用法错误」与「结构硬伤」同为 1，CI 分不清是件坏了还是命令写错了）：
      0 = 通过（或只有纯提示档：PBR 缺 normal/emissive、DRAWCALL_*）
      1 = 结构硬伤（NO_IMAGE / EXTERNAL_IMG / NON_POT）
      2 = 用法错误（路径不存在、给了目录、不是 .glb、探针拒绝解析）—— 与项目 `rc>=2 = 没跑成` 契约一致
    """
    from glb.glb_texture_peek import probe_texture, _verdict  # 延迟 import，避免拖慢 run.py 启动
    path = Path(a.path)
    if path.is_dir():
        print(f"用法错误：texture 只接受单个 .glb 文件，收到目录 {path}。"
              f"\n  例：python _rigcheck\\run.py texture rigcheck-dist\\<资产>\\x.glb", file=sys.stderr)
        return 2
    if not path.exists():
        print(f"用法错误：找不到 {path}", file=sys.stderr)
        return 2
    if path.suffix.lower() != ".glb":
        print(f"用法错误：texture 只读 .glb，收到 {path.name}"
              f"（{'无扩展名' if not path.suffix else path.suffix}）", file=sys.stderr)
        return 2
    try:
        r = probe_texture(str(path))
    except SystemExit as e:      # load_glb 的「不是 GLB」等拒绝 → 用法错误，不是件坏了
        print(f"用法错误：{e}", file=sys.stderr)
        return 2
    r["verdict"] = _verdict(r)
    # 打印判读（与探针 main 同款，但这里走库函数避免双解析）
    from glb.glb_texture_peek import REV
    print(f"== 贴图/材质结构检查 {r['file']} (rev {REV}) ==")
    print(f"  materials={r['n_materials']}  textures={r['n_textures']}  images={r['n_images']}"
          f"  external={r['external_images']}")
    if r["unique_sizes"]:
        sizes_desc = " ".join(f"{u['w']}x{u['h']}{'✓POT' if u['pot'] else '✗非2幂'}"
                              for u in r["unique_sizes"])
        print(f"  贴图尺寸: {sizes_desc}")
        print(f"  总 texel={r['total_texels']:,}  显存≈{r['vram_mb']} MB (RGBA8)")
    miss = {k: v for k, v in r["slot_missing"].items() if v > 0}
    ext = {k: v for k, v in r["slot_external"].items() if v > 0}
    if miss:
        print(f"  ⚠ PBR 槽位缺失: {miss}")
    if ext:
        print(f"  ⚠ 外链贴图（未 pack）影响槽位: {ext}")
    if not miss and not ext:
        print(f"  ✓ PBR 槽位齐全、无外链")
    cap = int(getattr(a, "tex_max", 2048) or 0)
    if cap and r["unique_sizes"]:
        over = [u for u in r["unique_sizes"] if max(u["w"], u["h"]) > cap]
        if over:
            big = max(max(u["w"], u["h"]) for u in over)
            print(f"  ⚠ 贴图超 {cap}px 上限：{big}px（{len(over)} 种尺寸）"
                  f"  解码≈{r['vram_mb']} MB —— 默认口径 2K（docs/210 §默认 2K）")
            r["tex_oversize"] = {"cap": cap, "max_side": big, "n_sizes": len(over)}
    print(f"  主判词: {r['verdict']}")
    if a.out:
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        from rigcheck_util import write_json
        write_json(out, r)
        print(f"  → 读数 {out}")
    # 结构硬伤退 1（结构闸门口径），纯提示档（PBR 缺 normal/emissive、DRAWCALL_*）退 0
    return 1 if r["verdict"] in ("NO_IMAGE", "EXTERNAL_IMG", "NON_POT") else 0


def cmd_route(a) -> int:
    """裙骨级联读数诊断：failure_class → 推荐/禁走路线。纯读 JSON，不开 Blender。"""
    import json as _json
    from skirt.skirt_route import diagnose
    try:
        with open(a.cascade, encoding="utf-8") as f:
            doc = _json.load(f)
    except (OSError, ValueError) as e:
        print(f"用法错误：route 读不了 {a.cascade}：{e}", file=sys.stderr)
        return 1
    out = diagnose(doc, leaves=a.leaves)
    print("ROUTE " + _json.dumps(out, ensure_ascii=False))
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            _json.dump(out, f, ensure_ascii=False, indent=1)
    return 2 if out["escalate"] else 0


def cmd_multipart(a) -> int:
    """原生多部件 GLB 的 L0 结构 + 逐件 UV/贴图审计（docs/751）。

    退出码同探针：0 = L0 无 ERROR（成本判词 DRAWCALL_BAD 不算结构坏）；1 = L0 有 ERROR；
    2 = 用法错误。观感密度仍归 glb_uv_peek，本命令不产 S3 闸门判词。
    """
    from multipart_audit import REV, TINY_TEX_SIDE, probe_multipart, probe_obj  # 延迟 import
    path = Path(a.path)
    if path.is_dir() or not path.exists() or path.suffix.lower() not in (".glb", ".obj"):
        print(f"用法错误：multipart 只接受存在的单个 .glb / .obj 文件，收到 {path}", file=sys.stderr)
        return 2
    r = probe_obj(str(path)) if path.suffix.lower() == ".obj" else probe_multipart(str(path))
    s = r["summary"]
    print(f"== 多部件逐件审计 {r['file']} (rev {REV}) ==")
    l0 = r["l0"]
    print(f"  L0: {'OK' if l0['ok'] else 'ERROR'}  errors={l0['n_errors']} warnings={l0['n_warnings']}")
    for i in l0["issues"][:10]:
        print(f"    [{i['severity']}] {i['code']} @ {i['where']}: {i['msg']}")
    if l0["n_errors"] + l0["n_warnings"] > 10:
        print(f"    … 另有 {l0['n_errors'] + l0['n_warnings'] - 10} 条，详见 --out 读数")
    if s:
        print(f"  parts={s['n_parts']}  drawcalls={s['n_drawcalls']}  材质={s['n_materials_used']}"
              f"  有UV={s['n_uv_parts']}  有贴图={s['n_tex_parts']}")
        ext_label = "缺贴图件" if r.get("format") == "obj" else "外链"
        print(f"  UV岛合计={s['n_islands']}  小贴图≤{TINY_TEX_SIDE}²={s['n_tiny_tex']}"
              f"  非POT={s['n_non_pot']}  {ext_label}={s['n_external_tex']}  显存≈{s['vram_mb']}MB")
        for p in r["parts"][:12]:
            print(f"    {p['name']}: {p['verts']}v/{p['tris']}t 岛={p['islands']}"
                  f" 贴图={(p['slots'].get('baseColor') or {}).get('w', 0)}px"
                  f" flags={','.join(p['flags']) or '-'}")
        if len(r["parts"]) > 12:
            print(f"    … 另有 {len(r['parts']) - 12} 件，详见 --out 读数")
    print(f"  判词: {r['verdict_code']}  码: {r['codes']}")
    if a.out:
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        from rigcheck_util import write_json
        write_json(out, r)
        print(f"  → 读数 {out}")
    return 1 if not l0["ok"] else 0


def deform_needs_glb(pd: dict) -> tuple[bool, str]:
    """.blend 侧形变读数能不能当交付数：不能就返回 (True, 为什么)。

    两条判据（AGENTS 硬规矩「交付数字只认 GLB」的机器化，R38-F6）：
      ① 空跑：带约束的骨架（Rigify DEF-*/ARP）在 .blend 里转被约束当场覆盖，
         复合姿态 blocked / 关键词匹配不上 → "0 runs" 会被当成判过；
      ② 非骨架修改器：glTF 不把修改器栈烘进几何（CORRECTIVE_SMOOTH/SUBSURF…），
         引擎里没有这些形变，而 probe_deform 量的是依赖图求值后的网格 →
         .blend 读数偏乐观。此前 ② 完全不在触发条件里，且 `non_exported_modifiers`
         在 manifest 固化时整段丢弃（F6 病根：asset.json 看不出它是 .blend 侧读数）。
    两条都只看报告字段，不猜文件名，纯函数（可单测、不碰 Blender）。
    """
    skipped = sum(1 for r in (pd.get("named_poses") or []) if r.get("skipped"))
    blocked = pd.get("poses_blocked") or 0
    nex = pd.get("non_exported_modifiers") or []
    why = []
    # R40-F1：posres_run=0（一条都没跑）也属于「空跑」，此前只认 blocked/skipped 计数，
    # 0 条跑完会被当成判过。
    if (pd.get("poses_run") or 0) == 0:
        why.append("poses_run=0（一条姿态都没跑）")
    if skipped or blocked:
        why.append(f"复合姿态空跑 skipped={skipped} blocked={blocked}")
    if nex:
        kinds = sorted({str(x.get("type") or x) if isinstance(x, dict) else str(x) for x in nex})
        why.append(f"{len(nex)} 个非骨架修改器不随 GLB 走（{','.join(kinds)}）")
    return (bool(why), "；".join(why))


def _resolve_shots_mode(a) -> str:
    """--shots 的生效值：显式给的优先；留空时**新件默认 auto**、老件关。

    新件的判据是 `--out` 指向的 asset.json 不存在——这件第一次交付，恰恰是最该有
    「长什么样」留痕的时刻。老件重交付默认关（四视图 30–50s，不该拖慢每次维护）。
    """
    mode = getattr(a, "shots", "") or ""
    if mode:
        return mode
    out = getattr(a, "out", "") or ""
    try:
        return "auto" if out and not Path(out).exists() else ""
    except OSError:
        return ""


def _deliver_shots(a, glb: Path, out_path: str) -> str:
    """deliver --shots auto 的共用段：渲一张交付现状图 → 返回 deliver_shots.json 路径。

    失败不拦交付（照 --s3gate auto 的口径）：打印 + 落 error.log，返回 ""，
    manifest 就不写 checks.shots——「没留下图」要在日志里可见，不能装成留下过。
    """
    import deliver_shots as _dsh
    od = _dsh.outdir_for(Path(out_path))
    print(f"复检：交付现状图（--shots auto）→ {od}")
    r = _dsh.render(glb, od, size=getattr(a, "shots_size", 512),
                    front_axis=getattr(a, "shots_front_axis", ""))
    if r.get("ok"):
        sha = str(r.get("contact_sha256") or "")[:12]
        print(f"  ok {r.get('contact')}（{r.get('elapsed_s')}s，sha {sha}）")
        for n in r.get("notes") or []:
            print(f"    {n}")
        return str(od / "deliver_shots.json")
    print(f"  注意： 交付现状图失败（{r.get('error')}）——不拦交付；日志 {r.get('error_log')}")
    return ""


def _deliver_s3gate(a, asset, tag, rep_dir, glb):
    """--s3gate auto/显式：只冻结读数，不改交付裁决（闸崩了也照常交付）。"""
    if getattr(a, "s3gate", "") == "auto":
        s3_json = rep_dir / f"{asset}{tag}_s3gate.json"
        err_log = rep_dir / f"{asset}{tag}_s3gate_error.log"
        print(f"  s3gate auto → {s3_json.name}（只记录，不拦交付）")
        try:
            import s3gate as _s3
            _s3.main([str(glb), "--json", str(s3_json)])
            if err_log.exists():
                err_log.unlink()          # 上一轮崩溃日志已过时，别让旧坑冒充新坑
            a.s3gate = str(s3_json)
        except Exception as e:  # 读数异常不该把交付整条链带走
            # 但必须留痕：吞掉 traceback = 同类 bug 再埋几个月（rev=2 的 GLB KeyError 就是这么埋的）。
            import traceback
            err_log.write_text(
                f"# s3gate auto 失败\n# glb: {glb}\n# asset: {asset}{tag}\n"
                f"# {type(e).__name__}: {e}\n\n" + traceback.format_exc(), encoding="utf-8")
            print(f"  s3gate auto 失败（{type(e).__name__}: {e}）→ {err_log.name}；"
                  "本次不冻结 checks.s3gate")
            a.s3gate = ""
    elif getattr(a, "s3gate", ""):
        err_log = rep_dir / f"{asset}{tag}_s3gate_error.log"
        if err_log.exists():
            err_log.unlink()


def _deliver_hand(a, asset, tag, rep_dir, blend):
    """--hand：五栏手部验收并联进交付。默认只记账，`--hand fail` 才拦。"""
    if getattr(a, "hand", ""):
        hand_json = rep_dir / f"{asset}{tag}_hand.json"
        try:
            hand_json.unlink()
        except FileNotFoundError:
            pass
        print(f"  手部验收 {a.hand} → {hand_json.name}")
        p_h = run_blender("hand_accept.py", ["--side", "both", "--json", str(hand_json)],
                          blend=blend, verbose=a.verbose)
        if _crash("手部验收", p_h, hand_json):
            if a.hand == "fail":
                _die("手部验收崩溃（rc=%s）→ 本轮无手部读数，交付中止" % p_h.returncode)
        else:
            try:
                hrep = json.loads(hand_json.read_text(encoding="utf-8"))
                hstate, hwhy = hand_block_state(hrep, a.hand)
            except Exception as e:      # 报告坏掉也要留痕，不能静默当 PASS
                hstate, hwhy = "SKIP_OR_BROKEN", f"报告读不出：{type(e).__name__}: {e}"
            print(f"  手部验收 {hstate}：{hwhy}")
            if a.hand == "fail" and hstate in ("FAIL", "SKIP_OR_BROKEN"):
                _die(f"hand fail：{hwhy} → 见 {hand_json.name}")


def _deliver_defects(a, asset, tag, rep_dir, glb):
    """--defects：判词来自「印得出/看得见」两轴。auto 只记账，strict 用 render 硬线拦。"""
    if getattr(a, "defects", ""):
        d_json = rep_dir / f"{asset}{tag}_defects.json"
        err_log = rep_dir / f"{asset}{tag}_defects_error.log"
        print(f"  defects {a.defects} → {d_json.name}")
        try:
            import defect_inv as _di
            _r = _di.measure(str(glb))
            d_json.write_text(json.dumps(_r, ensure_ascii=False, indent=1), encoding="utf-8")
            if err_log.exists():
                err_log.unlink()
            si = _r.get("selfint", {}) or {}
            print(f"  defects: render={_r['verdict']['render']} print={_r['verdict']['print']}"
                  f"｜同件≥2mm 自交 {si.get('same_dep_ge_2mm')} 对、翻转 {_r['topology']['flip_edges']} 条、"
                  f"水密={_r['topology']['watertight']}")
            if a.defects == "strict" and _r["verdict"]["render"] != "PASS":
                _die(f"defects strict：render 硬线不过（同件≥2mm 自交 {si.get('same_dep_ge_2mm')}、"
                     f"翻转 {_r['topology']['flip_edges']}）→ 见 {d_json.name}")
        except SystemExit:
            raise
        except Exception as e:               # 读数异常不带走整条链，但必须留痕
            import traceback
            err_log.write_text(f"# defects 失败\n# glb: {glb}\n# asset: {asset}{tag}\n"
                               f"# {type(e).__name__}: {e}\n\n" + traceback.format_exc(), encoding="utf-8")
            print(f"  defects 失败（{type(e).__name__}: {e}）→ {err_log.name}")


DELIVER_STEPS = ("split", "gate", "bind", "deform", "anim")


def _deliver_scope(a) -> tuple[int, int]:
    """`--from/--to` → 步骤下标闭区间。**只认名字不认序号**：`1/5` 是打印布局，
    `--from 3` 到底指 bind 还是 deform 有 0/1-based 歧义，名字不会错。
    """
    def _idx(v, flag, default: int) -> int:
        if not v:
            return default
        s = str(v).strip().lower()
        if s not in DELIVER_STEPS:
            _die(f"{flag} {v!r} 不认识：可选 {', '.join(DELIVER_STEPS)}")
        return DELIVER_STEPS.index(s)

    lo = _idx(getattr(a, "from_step", ""), "--from", 0)
    hi = _idx(getattr(a, "to_step", ""), "--to", len(DELIVER_STEPS) - 1)
    if lo > hi:
        _die(f"--from {DELIVER_STEPS[lo]} 在 --to {DELIVER_STEPS[hi]} 之后：范围为空")
    return lo, hi


def _reuse_note(rep: Path, label: str) -> str:
    """复用旧读数必须带上写盘时间——人一眼能看出这个数有多旧（R21-F4 的教训：
    旧报告冒充本轮读数的唯一防线，是让复用这件事在日志里刺眼）。"""
    import datetime as _dt
    try:
        m = _dt.datetime.fromtimestamp(rep.stat().st_mtime).strftime("%m-%d %H:%M")
    except OSError:
        m = "?"
    return f"复用 {label}：{rep.name}（写于 {m}）"


def _scope_plan(asset: str, lo: int, hi: int, reps: dict, rep_dir: Path, tag: str) -> list:
    """`--dry-run` 的计划表：每步「会跑 / 会复用哪份旧文件 / 不需要」。

    三段要分开讲：`< lo` 是**前置依赖**（复用盘上读数，文件缺了就当场失败）；
    `> hi` 是**停在半路之后**（压根不需要，不算复用）。混成一句会让人
    在 `--to deform` 时以为还差一份 anim 报告才跑得动。
    """
    out = []
    for i, name in enumerate(DELIVER_STEPS):
        if lo <= i <= hi:
            out.append(f"  {i + 1}/5 {name:<7} 跑")
            continue
        if i > hi:
            out.append(f"  {i + 1}/5 {name:<7} 不需要（停在 {DELIVER_STEPS[hi]}）")
            continue
        rep = reps.get(name)
        if rep is None:
            out.append(f"  {i + 1}/5 {name:<7} 复用（内存/无报告文件）")
        elif rep.is_file():
            out.append(f"  {i + 1}/5 {name:<7} " + _reuse_note(rep, name))
        else:
            out.append(f"  {i + 1}/5 {name:<7} 复用**但文件不存在**：{rep.name} ← 会当场失败")
    tail = ("固化 asset.json" if hi == len(DELIVER_STEPS) - 1
            else f"停在 {DELIVER_STEPS[hi]}，不固化 asset.json")
    out.append(f"  末步：{tail}")
    return out


def cmd_deliver(a) -> int:
    asset = a.asset
    if getattr(a, "primary_outfit", ""):
        _die("deliver 不支持 --primary-outfit（metadata-only）：先跑 deliver，"
                         "再用 manifest.py --primary-outfit 单独声明顶层归属")
    blend, glb = Path(a.blend).resolve(), Path(a.glb).resolve()
    _dry = getattr(a, "dry_run", False)
    for f in (blend, glb):
        if not f.exists():
            if _dry:      # dry-run 的本职就是把「跑之前该发现的问题」提前说出来
                print(f"  注意： 输入件不存在：{f}")
            else:
                _die(f"找不到 {f}")
    REPORTS.mkdir(exist_ok=True)
    # R15-F2/F9：报告文件名后缀从 DELIVER_CHAIN 取（与 manifest 参数同表定义，改一处即三处同步）
    # 多服饰：报告按服装分文件，否则第二套 deliver 会覆盖第一套的 gate/deform/anim 读数。
    # 落点 legacy/：deliver 链读数属跨资产一次性件（docs/218 根级冻结，toollint SKIP_DIRS 豁免 legacy）；
    # 曾硬编码根级，每轮 deliver 都触发 reports-root-frozen 红，事后手搬（matsuri 先例同在 legacy/）。
    _rep_dir = REPORTS / "legacy"
    _rep_dir.mkdir(exist_ok=True)
    _tag = f"_{a.outfit}" if getattr(a, "outfit", "") else ""
    _rep = {c["role"]: _rep_dir / f"{asset}{_tag}_{c['report']}.json" for c in DELIVER_CHAIN}
    gate_rep, deform_rep, anim_rep = _rep["gate"], _rep["deform"], _rep["anim"]
    bind_rep = _rep_dir / f"{asset}{_tag}_bind.json"  # check_bind 的报告（裁决字符串型，非文件，单列）
    split_rep = _rep_dir / f"{asset}{_tag}_split.json"

    # `--from/--to/--dry-run`：范围重跑（借参考仓 hello-3dneko `run_stage_range` 的形制）。
    # 省的不是「成功路径的 5 分钟」而是**失败后的第 2–5 次**：改完 bind 只需要从 bind 起重跑，
    # 拆件闸与结构闸（约 40% 时间）不动。代价是——跳过的步读的是**盘上的旧文件**，
    # 所以每一步复用都要打印文件名与写盘时间，`--dry-run` 更是先把整张计划表铺出来。
    _reps = {"split": split_rep, "gate": gate_rep, "bind": bind_rep,
             "deform": deform_rep, "anim": anim_rep}
    _lo, _hi = _deliver_scope(a)
    _run = {DELIVER_STEPS[i] for i in range(_lo, _hi + 1)}
    if getattr(a, "dry_run", False):
        print(f"\n== {asset} ==  dry-run：一行脚本都不跑")
        for _line in _scope_plan(asset, _lo, _hi, _reps, _rep_dir, _tag):
            print(_line)
        return 0
    if not (_lo == 0 and _hi == len(DELIVER_STEPS) - 1):
        print(f"  范围 {DELIVER_STEPS[_lo]} → {DELIVER_STEPS[_hi]}：跑 {len(_run)}/5 步，"
              f"其余复用盘上读数（各步会打印文件名与写盘时间）")

    # 三条并联读数（s3gate / hand / defects）挂在链首：`--from gate` 及之后一律不动它们，
    # 否则「只想重跑 bind」也要先烧掉 s3gate 的 GLB 扫描。
    if _lo == 0:
        # `--s3gate auto`：deliver 自己跑 s3gate，不再要求先手工跑一遍再把 JSON 传进来。
        # 只冻结读数（边界/非流形/同线分位/top-3 位置），**不改交付裁决**：s3gate 崩了也照常交付，
        # 因为闸自己崩掉比漏报更难发现（s3gate rev=2 的 GLB 漏映射就是这么埋了一整天）。
        _deliver_s3gate(a, asset, _tag, _rep_dir, glb)

        # `--hand`：五栏手部验收并联进交付（指数量/蹼比/跨链串/覆盖/20°动作档）。
        # 只记账默认不拦：手部红格多半是「几何多指」这类改不动的资产缺陷，让它拦住交付等于逼人
        # 跳过闸门（先例：defects 由 strict 降 auto）。出口件显式 `--hand fail`。
        _deliver_hand(a, asset, _tag, _rep_dir, blend)

        # `--defects`：判词来自「印得出/看得见」两轴（defect_inv），不是内部百分位。
        # auto 只记账不拦；strict 用 render 硬线（同件 ≥2mm 自交 0、翻转 0）拦交付。
        _deliver_defects(a, asset, _tag, _rep_dir, glb)

    _flag = {c["role"]: c["manifest_flag"] for c in DELIVER_CHAIN}

    def _manifest_opts() -> list:
        """两条交付路径（绑定件 / 静态件）共用的可选参数，避免各拼一份漂移。"""
        out = []
        if getattr(a, "outfit", ""):
            out += ["--outfit", a.outfit]
        for n in a.note or []:
            out += ["--note", n]
        for g in getattr(a, "gen", None) or []:
            out += ["--gen", g]
        for gv in getattr(a, "gen_variant", None) or []:
            out += ["--gen-variant", gv]
        if getattr(a, "s3gate", ""):
            out += ["--s3gate", a.s3gate]
        return out

    print(f"\n== {asset} ==")
    # R39-F5 / docs/738 方案 F：新交付件应落在 `绑定成品/<服装>/<生成线>/`。
    # **只提醒、不拦、不搬**：老件重跑 deliver 是常态（重跑会洗 known_limits），
    # 在这里拦等于把老件的正常维护路径堵死。搬件由人决定（deliver_layout 给落点）。
    try:
        import deliver_layout as _dl
        _flat = [f for f in (blend, glb) if _dl.is_flat(f)]
        if _flat:
            print("  注意： 交付件在**平铺**的 绑定成品/ 里——新规约是 绑定成品/<服装>/<生成线>/：")
            for f in _flat:
                print(f"    {f}")
            print("    落点参考：python _rigcheck\\deliver_layout.py --asset <资产> "
                  f"--outfit <服装> --line <生成线>")
            print("    （不拦不搬：老件重跑 deliver 是常态，指针逐位不动。）")
    except Exception as e:      # 提醒层坏掉不许挡住交付
        print(f"  注意： 布局提醒跳过（{e}）")
    # R21-F4：子步骤崩溃不得让「上一轮读数」冒充本轮（旧路径：probe 崩溃 rc=2 时
    # reports/ 里残留旧 JSON，manifest 照常读到并固化 → 交付绿灯但本轮从未量过）。
    # 两条护栏：每步开跑前删旧报告（崩溃 = 不产出新文件，manifest 无从读到残留）；
    # 报告缺失或 rc≥2 一律按崩溃处理——脚本内部抛异常时 Blender 可能仍以 0/1 退出，
    # 「文件没产出」才是崩溃的可靠判据，不能只看 rc。
    def _fresh(rep: Path):
        try:
            rep.unlink()
        except FileNotFoundError:
            pass

    def _stop_after(step: str, rc: int):
        """`--to` 正好停在这一步：报续跑命令并返回退出码；否则 None（继续往下）。

        必须**每步各自判**，不能只在链尾判一次——`--to gate` 若靠链尾那处统一返回，
        中间的 bind/deform/anim 三步已经先跑过了（而且会拿盘上没有的报告去判，直接 rc=2）。
        """
        if DELIVER_STEPS.index(step) != _hi or _hi == len(DELIVER_STEPS) - 1:
            return None
        print(f"\n  停在 {step}：不固化 asset.json（--to 只跑到这一步）")
        print(f"  接着跑：python _rigcheck/run.py deliver --from {DELIVER_STEPS[_hi + 1]} "
              f"--asset {asset} --blend <blend> --glb <glb> --out <out>")
        return rc

    # 1/5 拆件闸（docs/793 权威）：`skillxref` ④ 点过名——deliver 链不含拆件闸，
    # 拆件 FAIL 也照交。这里前移到交付第一步，FAIL 直接拒绝交付（不产新读数、不洗台账）。
    _shots_mode = _resolve_shots_mode(a)
    if not getattr(a, "shots", "") and _shots_mode == "auto":
        print("新件默认留现状图（--shots auto；老件重交付要显式开）")

    if "split" in _run:
        print("1/5 拆件闸")
        _fresh(split_rep)
        p = in_blender(blend, _script("split_gate"), ["--out", str(split_rep)], verbose=a.verbose)
        if _crash("拆件闸", p, split_rep):
            return 2
        try:
            sgd = json.loads(split_rep.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            print("  注意： 拆件闸报告读取失败——本轮无读数，不固化，退出码 2")
            return 2
    else:
        print("1/5 拆件闸：" + _reuse_note(split_rep, "拆件闸"))
        try:
            sgd = json.loads(split_rep.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _die(f"--from {DELIVER_STEPS[_lo]} 要复用拆件闸读数，但 {split_rep.name} "
                 f"读不到——先跑一次 `--to split` 或全链")
    s_verdict = sgd.get("verdict")
    s_stats = sgd.get("stats") or {}
    _uv = s_stats.get("uv") or {}
    print(f"  → {s_verdict}（件数={s_stats.get('parts')} "
          f"{'UV重叠=' + str(_uv.get('overlap_cells')) if _uv.get('cells') and _uv.get('parts_with_uv', 0) >= 2 else 'UV=SKIP'} "
          f"最大件顶点={s_stats.get('max_vert_share', 0):.0%}）")
    if str(s_verdict).upper().startswith("SPLIT_FAIL"):
        print("  拒绝交付：拆件形态未过门（docs/793）。没拆件的件先拆件，"
              "交付口不设豁免（2026-12-06 定：豁免等于把闸门作废）。")
        return 1
    _r = _stop_after("split", 0)
    if _r is not None:
        return _r

    if "gate" in _run:
        print("2/5 结构闸门")
        _fresh(gate_rep)
        p = run_py("glb_gate", [str(glb), "--out", str(gate_rep), "--quiet"], verbose=a.verbose)
        if _crash("结构闸门", p, gate_rep):
            return 2
    else:
        print("2/5 结构闸门：" + _reuse_note(gate_rep, "结构闸"))
        if not gate_rep.is_file():
            _die(f"--from {DELIVER_STEPS[_lo]} 要复用结构闸读数，但 {gate_rep.name} 不存在——"
                 f"先跑一次 `--to gate` 或全链")
    verdict, ok, bad = summarise_gate(gate_rep)
    print(f"  → {verdict} (PASS {ok} / FAIL {bad})")
    _r = _stop_after("gate", 1 if bad else 0)
    if _r is not None:
        return _r

    if getattr(a, "bind_intent", "bind") == "static":
        # 静态展示件（bind=na）：2–4 步不跑。没有骨架可摆、没有动作可逐帧，
        # 硬跑 check_bind 只会拿到 no-weights，把「这件本来就不绑」堵成 BLOCKED。
        print("3/5 绑定：跳过（--bind-intent static → bind=na）")
        print("4/5 形变：跳过（静态件无骨架可摆）")
        print("5/5 动作：跳过（静态件不带动作）")
        if _hi < len(DELIVER_STEPS) - 1:
            # `--to gate` 停在半路：读数有了，但不固化 asset.json——
            # 固化是「全链跑过」的凭证，半程固化等于把 uploaded 指针指到没量全的件上。
            print(f"  停在 {DELIVER_STEPS[_hi]}：不固化 asset.json（--to 只跑到这一步）")
            return 1 if bad else 0
        _shots_json = ""
        if _shots_mode == "auto":
            _shots_json = _deliver_shots(a, glb, a.out)
        print("固化 asset.json（bind=na）")
        margs = ["--asset", asset, "--kind", a.kind, "--source", a.source,
                 "--blend", str(blend), "--glb", str(glb), _flag["gate"], str(gate_rep),
                 _flag["split"], str(split_rep),
                 "--bind", "na", "--out", a.out] + _manifest_opts()
        if _shots_json:
            margs += ["--shots", _shots_json]
        p = run_py("manifest", margs, verbose=a.verbose)
        print("  " + (p.stdout.strip().splitlines()[-1] if p.stdout.strip() else p.stderr.strip()[-300:]))
        if p.returncode >= 2:
            print("  注意： manifest 崩溃——asset.json 未固化完整，退出码 2")
            return 2
        return 1 if bad else 0

    if "bind" in _run:
        print("3/5 绑定")
        _fresh(bind_rep)
        p = in_blender(blend, _script("check_bind"), ["--out", str(bind_rep)], verbose=a.verbose)
        if _crash("绑定步", p, bind_rep):
            return 2
        try:
            recs = json.loads(bind_rep.read_text(encoding="utf-8")).get("records")
        except (OSError, ValueError):
            recs = None
    else:
        print("3/5 绑定：" + _reuse_note(bind_rep, "绑定步"))
        try:
            recs = json.loads(bind_rep.read_text(encoding="utf-8")).get("records")
        except (OSError, ValueError):
            recs = None
    if not recs:
        # R31-F1：绑定判据只留 JSON 一条通道。旧的文本正则回退与 parse_bind_records
        # 是同构的两份判据，探针改文案就静默漂移——宁可不出数，不出第二份数。
        # 空 records 同样按无读数：零网格时「没有一条不合格」不等于「全部合格」。
        print("  注意： 绑定步 JSON 无 records——本轮无读数，不固化，退出码 2")
        return 2
    bind, bind_notes = parse_bind_records(recs)
    extra = sorted({x for r in recs for x in (r.get("extra") or [])})
    print(f"  → bind={bind}" + ("" if bind == "ok" else "  注意："))
    for n in bind_notes:
        print(f"    {n}")
    if extra:
        print(f"    注意： 非骨架修改器 {extra}：glTF 不导出修改器栈，导出后形变可能和 .blend 不一致")
    _r = _stop_after("bind", 1 if (bind != "ok" or bad) else 0)
    if _r is not None:
        return _r

    if "deform" in _run:
        print(f"4/5 合成形变（每骨单轴 ±{a.deg:g}°）")
        deform_args = ["--out", str(deform_rep), "--deg", a.deg]
        if a.poses:
            deform_args.append("--poses")
        _fresh(deform_rep)
        p = in_blender(blend, _script("probe_deform"), deform_args, verbose=a.verbose)
        if _crash("形变步", p, deform_rep):
            return 2

        # 交付数字只认 GLB（AGENTS 硬规矩）。两条触发走同一段补跑（判据在 deform_needs_glb）：
        # 空跑 = 约束把旋转接管；非骨架修改器 = glTF 不带修改器栈，引擎几何与 .blend 不同。
        # 不改变无约束且无修改器资产的历史口径（它们 .blend 读数逐位不变）。
        try:
            pd = json.loads(deform_rep.read_text(encoding="utf-8"))
            need_glb, why = deform_needs_glb(pd)
            if need_glb:
                print(f"  注意： .blend 形变读数不作交付数（{why}），改用 GLB 重跑")
                # glb_probe 自己 import GLB，不能走 in_blender(glb,...) —— Blender 打不开 GLB。
                # 它要求 --glb/--out，其余参数原样透传给 probe_deform。
                glb_args = ["--glb", str(glb), "--out", str(deform_rep), "--deg", str(a.deg)]
                if a.poses:
                    glb_args.append("--poses")
                _fresh(deform_rep)   # 补跑前删 blend 侧读数：补跑崩溃时它不得冒充最终读数
                p2 = run_blender(_script("glb_probe"), glb_args,
                                 keep=DIGEST.get(_script("glb_probe"), DIGEST[_script("probe_deform")]))
                if _crash("GLB 形变补跑", p2, deform_rep):
                    return 2
        except (OSError, ValueError) as e:
            print(f"  注意： 形变报告读取失败，跳过 GLB 补跑：{e}")
    else:
        print("4/5 合成形变：" + _reuse_note(deform_rep, "形变步"))
        if not deform_rep.is_file():
            _die(f"--from {DELIVER_STEPS[_lo]} 要复用形变读数，但 {deform_rep.name} 不存在——"
                 f"先跑一次 `--to deform` 或全链")

    _r = _stop_after("deform", 1 if (bind != "ok" or bad) else 0)
    if _r is not None:
        return _r

    if "anim" in _run:
        print("5/5 自带动作逐帧（GLB 侧权威；AGENTS 硬规矩「交付数字只认 GLB」）")
        # R21-F2：deliver 链 anim 环改走 glb_probe --probe anim。
        # 旧路径（in_blender(blend, anim_probe, ...)）在 8 件交付件上实测 14/40 覆盖 + 4 幻影名
        # （test_anim_side.py）：blend 侧动作集与 GLB 导出后不重合，读数无法对应交付件。
        # glb_probe 要求 --glb/--out，其余参数原样透传给 anim_probe（--step）。
        glb_anim_args = ["--glb", str(glb), "--out", str(anim_rep), "--probe", "anim", "--step", str(a.step)]
        _fresh(anim_rep)
        p = run_blender(_script("glb_probe"), glb_anim_args,
                        keep=DIGEST.get(_script("glb_probe"), DIGEST[_script("anim_probe")]))
        if _crash("动作步", p, anim_rep):
            return 2
    else:
        print("5/5 自带动作：" + _reuse_note(anim_rep, "动作步"))
        if not anim_rep.is_file():
            _die(f"--from {DELIVER_STEPS[_lo]} 要复用动作读数，但 {anim_rep.name} 不存在——"
                 f"先跑一次 `--to anim` 或全链")

    _shots_json = ""
    if _shots_mode == "auto":
        _shots_json = _deliver_shots(a, glb, a.out)
    print("固化 asset.json")
    margs = ["--asset", asset, "--kind", a.kind, "--source", a.source,
             "--blend", str(blend), "--glb", str(glb),
             _flag["gate"], str(gate_rep), _flag["deform"], str(deform_rep), _flag["anim"], str(anim_rep),
             _flag["split"], str(split_rep),
             "--bind", bind, "--out", a.out]
    margs += _manifest_opts()
    if _shots_json:
        margs += ["--shots", _shots_json]
    p = run_py("manifest", margs, verbose=a.verbose)
    print("  " + (p.stdout.strip().splitlines()[-1] if p.stdout.strip() else p.stderr.strip()[-300:]))
    # 「没跑」必须在交付日志里可见：否则下一轮盘点会看到「checks.s3gate 全缺」，
    # 又分不清是没开、崩了、还是压根没跑（rev=1 的归因错误就是这么来的）。
    if not getattr(a, "s3gate", ""):
        print("  s3gate: not run（checks.s3gate 本次为空；要留读数用 --s3gate auto）")
    if p.returncode >= 2:
        print("  注意： manifest 崩溃——asset.json 未固化完整，退出码 2")
        return 2
    return 1 if (bind != "ok" or bad) else 0


def cmd_audit(a) -> int:
    """权重硬分段/错绑体检（docs/016）。R43-F7：补 --out 机读出口。

    此前唯一出口是两个子探针的 print + DIGEST 子串摘要（改文案即静默断掉）；
    --out 时两探针各落一份 JSON（`<base>.weight.json` / `<base>.misbind.json`），
    verbose 关掉探针逐行输出、人看 run.py 自己的段标题。
    """
    # 147 B1：子探针崩溃不再吞（旧版 rc≥2 只打「注意」仍 return 0——静默假成功）
    rc = 0
    out = getattr(a, "out", None)
    stem = Path(out).with_suffix("") if out else None
    # 落盘时探针的人读输出关掉、改读 JSON；keep=None 显式关掉 DIGEST 子串摘要——
    # 否则 quiet 把关键词全吞掉，run() 会打出「keep 关键词 0 命中」的假警报
    # （R43-F7 实测：DIGEST 正是这条通道的病根，不能拿它当「已修」的证明）。
    q = ["--quiet"] if out else []
    keep = None if out else _UNSET
    print("\n== 权重分布（硬分段还是平滑）==")
    p = run_blender(_script("weight_audit"),
                    (["--out", str(stem) + ".weight.json"] if stem else []) + q,
                    blend=a.blend, keep=keep, verbose=a.verbose)
    rc = max(rc, min(p.returncode, 1) if p.returncode < 2 else 2)
    print(f"\n== 错绑（顶点离主导骨 > {a.tol * 1000:.0f}mm）==")
    p = run_blender(_script("misbind_audit"),
                    ["--tol", a.tol] + (["--out", str(stem) + ".misbind.json"] if stem else []) + q,
                    blend=a.blend, keep=keep, verbose=a.verbose)
    rc = max(rc, min(p.returncode, 1) if p.returncode < 2 else 2)
    return rc


def cmd_response(a) -> int:
    """件×骨召回体检（docs/1067 §六点十二）：该动的件，动了没有。

    与 `audit` 的分工：`audit` 看"顶点离主导骨多远"（静态距离），本命令看动态响应——
    把那根骨按世界轴转 `--deg`，量该件的 p95 位移 / 骨末端弧长。
    芦花实测三条岔开：`audit` 报 MISBOUND 39%、`weights` 报 purity 95.5% CLEAN，
    只有这里把"外套整体挂头骨、抬臂 0 位移"报出来。
    """
    argv = ["--deg", str(a.deg), "--rmin", str(a.rmin), "--anchor-top", str(a.anchor_top)]
    if a.out:
        argv += ["--out", a.out]
    if a.quiet:
        argv += ["--quiet"]
    p = run_blender(_script("response_probe"), argv, blend=a.blend,
                    keep=None if a.out else _UNSET, verbose=a.verbose)
    return min(p.returncode, 1) if p.returncode < 2 else 2


def cmd_controls(a) -> int:
    """控制骨口径形变复测（docs/763）：摆 `DEF-x → x_fk` 驱动骨，不摆 DEF 骨本身。

    与 `audit` / `where` 的分工：`where` 查单骨单轴最坏的边（要 `.blend`、要能摆），
    本命令跑**整轮姿态**给出失败率，用于回答「换成真实姿态路径，56% 还成不成立」。
    """
    argv = ["--out", a.out, "--deg", str(a.deg), "--top", str(a.top)]
    if a.bones:
        argv += ["--bones", a.bones]
    p = run_blender(_script("deform_controls_sweep"), argv, blend=a.blend,
                    keep=("CONTROLS_SWEEP", " via "), verbose=a.verbose)
    return min(p.returncode, 1) if p.returncode < 2 else p.returncode


def cmd_playback(a) -> int:
    """动作播后体检（docs/764）：按存盘 IK_FK 播一遍，报腿/臂/脚摆，可用 `--fix` 修 IK 模式。

    与 `probe_deform` / `controls` 的分工：那两个量**摆出来的形变**（单骨单轴），
    本命令量**动作播出来的位移**——回答「这段 idle/walk 到底动没动、脚抬没抬」。
    2026-12-05 用它查出丛雨/芳乃/芦花三件 `walk_cycle` 脚摆 0.0mm（存盘 IK_FK=0.0）。
    """
    argv = ["--clip", a.clip, "--out", a.out] if a.out else ["--clip", a.clip]
    if a.fix:
        argv += ["--fix", "--write", a.write]
    if a.strict:
        argv += ["--strict"]
    p = run_blender(_script("anim_playback"), argv, blend=a.blend,
                    keep=("ARM ", "CLIP ", "AFTER ", "FIX "), verbose=a.verbose)
    return min(p.returncode, 1) if p.returncode < 2 else p.returncode


def cmd_normals(a) -> int:
    """布片朝向体检（docs/780）：哪一片是整片翻面、哪一片是重复面。

    `--fix-consistency` 用 recalc_face_normals 把**片内**绕序统一（不动整片朝向）。
    为什么需要：w 为负只可能是朝向反了，而这片资产 57 片里 FLIPPED=0——是片内局部翻面；
    修完 661 面后，芳乃右臂 t=+0.8 从 **-1.03 → -0.30**，仍然 <0.5 ⇒ 那条手臂确实没袖子。
    """
    argv = []
    if a.out:
        argv += ["--out", a.out]
    if a.fix_consistency:
        argv += ["--fix-consistency"]
    if a.fix_flip:
        argv += ["--fix-flip", a.fix_flip]
    if a.strict:
        argv += ["--strict"]
    p = run_blender(_script("normals_audit"), argv, blend=a.blend,
                    keep=("PIECE ", "NORMALS ", "FIXED ", "WROTE "), verbose=a.verbose)
    return min(p.returncode, 1) if p.returncode < 2 else p.returncode


def cmd_solid(a) -> int:
    """广义缠绕数判「骨在皮里」（docs/778）：对开口/多层/自交的三角汤也成立。

    与 `inside`（裸距离）的分工：`inside` 只能报「离最近表面多远」，无法回答「在不在里面」——
    这份资产 48 个壳全带边界边，那个问题在距离口径下没有定义。GWN 用有符号立体角和回答它，
    而且**可加**：w = Σ w_piece，「逐件隐藏再算」与「一次求和」等价。
    实测丛雨 hand.L w=-0.03、芳乃 -0.34、莲 -0.02（手骨在所有几何之外）、芦花 0.89。
    """
    argv = []
    if a.out:
        argv += ["--out", a.out]
    if a.strict:
        argv += ["--strict"]
    p = run_blender(_script("bone_solid"), argv, blend=a.blend,
                    keep=("SOUP ", "BONE ", "SOLID "), verbose=a.verbose)
    return min(p.returncode, 1) if p.returncode < 2 else p.returncode


def cmd_cover(a) -> int:
    """骨周围有没有皮：按方位分桶数「这一圈占了几成」（docs/782）。

    与 `inside`/`solid` 的分工：`inside` 量「离最近表面多远」，`solid` 量「包住几层」，
    但两者对**单层壳**都给不出分辨率——`inside` 在丛雨上手骨报 bare=-231mm 直接绿，
    `solid` 只能报一个被正负抵消的 0。`cover` 只问「360° 里有几成方向站着皮」：
    实测丛雨 `forearm.L` 半径 32mm 内只有 **3 个顶点**、cover=0.08；芦花 `hand.L` cover=1.00。
    """
    argv = []
    if a.out:
        argv += ["--out", a.out]
    if a.bins:
        argv += ["--bins", str(a.bins)]
    if a.radius:
        argv += ["--radius", str(a.radius)]
    if getattr(a, "isolate", None):
        argv += ["--isolate", a.isolate]
    if getattr(a, "strict", False):
        argv += ["--strict"]
    p = run_blender(_script("bone_cover"), argv, blend=a.blend,
                    keep=("COVER ",), verbose=a.verbose)
    return min(p.returncode, 1) if p.returncode < 2 else p.returncode


def cmd_task(a) -> int:
    """任务卡（docs/792）：阶段/阻塞/下一步/验收/识图要求。纯读盘，不起 Blender。"""
    from rig import rig_task
    argv = []
    if a.all:
        argv.append("--all")
    elif a.asset:
        argv.append(a.asset)
    return rig_task.main(argv)


def cmd_split(a) -> int:
    """拆没拆件：对象数 / 材质数 / 最大连通壳占比（权威 docs/793）。

    与 weights/cover 的分工：那些问「这块皮绑得对不对」，本命令问「这块皮是不是
    和别的部位焊死在一起」。实测四件交付都是 1 个 Body + 132 个 WGT 辅助件、材质 1 个。
    """
    argv = []
    if a.out:
        argv += ["--out", a.out]
    p = run_blender(_script("split_audit"), argv, blend=a.blend,
                    keep=("SPLIT ", "  "), verbose=a.verbose)
    return min(p.returncode, 1) if p.returncode < 2 else p.returncode


def cmd_inside(a) -> int:
    """骨在不在皮里（docs/778）：骨段采样到最近表面的有符号距离。

    与 `audit`/`weights` 的分工：那两个问「权重对不对」，本命令问「骨有没有露在皮外」。
    实测四件 73 根 DEF 骨全部在内，最浅 49mm（芳乃 `DEF-shoulder.R`）——所以穿模
    不是「骨跑出皮」造成的，得往权重（docs/774）和贴皮余量上找。
    """
    argv = ["--skin", str(a.skin)]
    if a.out:
        argv += ["--out", a.out]
    if a.strict:
        argv += ["--strict"]
    p = run_blender(_script("bone_inside"), argv, blend=a.blend,
                    keep=("BONE ", "INSIDE "), verbose=a.verbose)
    return min(p.returncode, 1) if p.returncode < 2 else p.returncode


def cmd_prebind(a) -> int:
    """绑前闸门（§49/§50）：骨架判 OK/WARN/FAIL，判据是臂下垂角 + 手骨→腿骨段距离。

    为什么不看权重/网格：已串权的资产上"手皮/腿皮"的定义本身已被污染（批39：
    按权重分曲线非单调、按最近骨分曲线全平），所以在脏件上量"分不分得开"不可测。
    `--selftest` 跑合成骨架自测（bpy、零资产），CI 的 bpy-bind job 用它。
    """
    if getattr(a, "selftest", False):
        p = run_blender("prebind_selftest.py", [], label="prebind-selftest",
                        keep=("PREBIND_SELFTEST", "  FAIL "), verbose=a.verbose)
        return min(p.returncode, 1) if p.returncode < 2 else p.returncode
    paths = list(getattr(a, "paths", []) or [])
    if not paths:
        _die("prebind 需要至少一个 .blend/.glb，或给 --selftest")
    argv = list(paths)
    if getattr(a, "json_out", None):
        argv += ["--json", a.json_out]
    if getattr(a, "strict", False):
        argv += ["--strict"]
    p = run_blender("prebind_check.py", argv, label="prebind",
                    keep=("PREBIND ", "RESULT "), verbose=a.verbose)
    return min(p.returncode, 1) if p.returncode < 2 else p.returncode


def cmd_weights(a) -> int:
    """动态权重探针（docs/778）：转一根控制骨，量「谁真的跟着动」。

    与 `audit`（misbind_audit，欧氏距离）的分工：距离判据在 T-pose 上会放行——
    手伸出去，双马尾/袖口/裙片欧氏上就在手 5–10cm 内。本命令不看距离，看**形变后位移**：
    purity = 动了的顶点里「该链权重 >0.2」的比例。2026-12-05 实测丛雨 hand.L purity 40.8%
    （转动 20° 带走 2404 顶点，其中主导骨是 `thigh.L` 的有 1039 个），莲 100%。
    """
    argv = ["--chain", a.chain, "--side", a.side,
            "--deg", str(a.deg), "--thr", str(a.thr)]
    if a.out:
        argv += ["--out", a.out]
    if a.strict:
        argv += ["--strict"]
    p = run_blender(_script("weight_probe"), argv, blend=a.blend,
                    keep=("CHAIN ", "PROBE "), verbose=a.verbose)
    return min(p.returncode, 1) if p.returncode < 2 else p.returncode


def cmd_limits(a) -> int:
    """动作可用性体检（docs/765）：关节角超限 / 左右同相 / 骨长拉伸 / 整段幅度。

    与 `playback` 的分工：`playback` 答「动没动、脚抬没抬」，本命令答「动得对不对」。
    2026-12-05 用它查出 6 件的 afraid/agree/angry 三段是**定格姿势**（幅度 0mm），
    以及修好 IK_FK 后 walk 的膝 0..25°、相位 -0.68、骨长 0%（无角度限定问题）。
    """
    argv = []
    if a.clip:
        argv += ["--clip", a.clip]
    if a.out:
        argv += ["--out", a.out]
    if a.strict:
        argv += ["--strict"]
    p = run_blender(_script("anim_limits"), argv, blend=a.blend,
                    keep=("CLIP ",), verbose=a.verbose)
    return min(p.returncode, 1) if p.returncode < 2 else p.returncode


def cmd_walkgen(a) -> int:
    """程序化步态生成（docs/766）：轨迹 + 数值 IK + 脚掌压平 + 圆周平滑。

    与 `playback`/`limits` 的分工：那两个只读，回答「动没动、角度合不合规」；
    本命令**新建** `walk_cycle_v2`（原 action 保留），把脚按轨迹摆到位。
    2026-12-05 实测：脚掌俯仰 64° 摆在 0.5° 内、膝 0..40° 无反关节、骨长 0.00%。
    """
    argv = ["--stride", str(a.stride), "--lift", str(a.lift), "--frames", str(a.frames)]
    if a.write:
        argv += ["--write", a.write]
    if a.drop_stills:
        argv += ["--drop-stills"]
    if a.out:
        argv += ["--out", a.out]
    p = run_blender(_script("anim_walkgen"), argv, blend=a.blend,
                    keep=("KNEE_SIGN", "GEN ", "DROP_STILLS", "WROTE "), verbose=a.verbose)
    return min(p.returncode, 1) if p.returncode < 2 else p.returncode


def cmd_fkwalk(a) -> int:
    """非 Rigify 骨架的 FK 走循环（2026-12-09）：骨名族自动映射 + 逐骨实测摆动轴。

    与 `walkgen` 的分工：`walkgen` 写死 Rigify（`DEF-foot.L` / `thigh_fk.*`），mixamo 类骨架会
    `KeyError` 退出；本命令按骨名族找腿/髋/臂、实测「前后摆是哪个本地轴」，再生成 24 帧 cycle
    并报落地读数。没有 IK，支撑相必然有浮空/轻穿与滑移，读数只报不改。
    """
    argv = ["--frames", str(a.frames), "--leg", str(a.leg), "--knee", str(a.knee), "--arm", str(a.arm)]
    if a.write:
        argv += ["--write", a.write]
    if a.out:
        argv += ["--out", a.out]
    p = run_blender(_script("anim_fkwalk"), argv, blend=a.blend,
                    keep=("FKWALK ",), verbose=a.verbose)
    return min(p.returncode, 1) if p.returncode < 2 else p.returncode


def cmd_forensics(a) -> int:
    """形变超线边归因：**不开 Blender**，直读 GLB，报「哪条边 / 两端权重 / 壳归属」（docs/760）。

    与 `where`（Blender，按骨定位最坏边）不重复：`where` 要 `.blend`，而 8 件交付件
    **只有 asset.json 的失败计数、没有 GLB、也没有边的身份**；本命令只吃 GLB，
    用于回答「这条边为什么会撕」——两端顶点、top3 权重、权重缺口、是否跨壳。
    """
    import deform_edge_forensics as fx
    argv = ["--top", str(a.top), "--deg", str(a.deg)]
    if a.bone:
        argv += ["--bone", a.bone]
    if a.max_poses:
        argv += ["--max-poses", str(a.max_poses)]
    if a.rows:
        argv += ["--rows"]
    if a.out:
        argv += ["--out", a.out]
    return fx.main([a.glb] + argv)


def cmd_where(a) -> int:
    """指定骨/轴/角度定位最坏的边（147 A1）。R43-F7：补 --out 机读出口。"""
    print(f"\n== {a.bone} {a.axis}±{a.deg:g}° 最坏的边 ==")
    out = getattr(a, "out", None)
    p = run_blender(_script("worst_edges"),
                    ["--bone", a.bone, "--axis", a.axis, "--deg", a.deg, "--top", a.top]
                    + (["--pure-weights"] if getattr(a, "pure_weights", False) else [])
                    + (["--via-controls"] if getattr(a, "via_controls", False) else [])
                    + (["--out", out, "--quiet"] if out else []),
                    blend=a.blend, keep=None if out else _UNSET, verbose=a.verbose)
    return min(p.returncode, 1) if p.returncode < 2 else p.returncode


def _stage_reads(stage) -> list:
    """某阶段该读的 docs 条目（brief「该读」的唯一取数口）。
    值漏尾逗号时退化成字符串——`list("abc")` 会给 ['a','b','c']，故显式兜底成单元素列表，
    形状由 test_brief_reads.py 钉住。"""
    sd = STAGE_DOCS.get(stage, ())
    return [str(sd)] if isinstance(sd, str) else list(sd)


def _work_items(w: Path):
    """.work 可复用清单：(相对路径列表, 有脚本的私有子目录名)。
    **限深 2 层**：只扫顶层会把「脚本进子目录」的资产报成 0 个可复用
    （莲 .work 顶层 0 / 递归 46，分放 6 个私有子目录）——与 705 冷启动卡点①同族：
    派生层扫不到 ≠ 盘上没有。"""
    items = sorted(str(p.relative_to(w)).replace("\\", "/")
                   for p in w.rglob("*")
                   if p.suffix in (".py", ".md") and len(p.relative_to(w).parts) <= 2)
    subs = [p.name for p in sorted(w.iterdir())
            if p.is_dir() and any(g.suffix in (".py", ".md") for g in p.rglob("*"))]
    return items, subs


def _next_step_text(d: Path) -> str:
    """说明.md「下一步」落点原文——判据单源在 status_scan._next_step_from_lines（搬家 2026-12-04）。

    本包装只负责「读这个目录的 说明.md」；权威日记在哪个树由 scan_asset 按账本落点判
    （见 rec["next_step"]），brief 优先取 rec 里的结果，不再拿 `root / rec["dir"]` 重拼目录。
    """
    sm = d / "说明.md"
    if not sm.exists():
        return ""
    return status_scan._next_step_from_lines(
        sm.read_text(encoding="utf-8", errors="replace").splitlines())


def cmd_brief(a) -> int:
    """单资产简报：进门一条命令拿到「在哪/有什么坑/该读什么/能复用什么」。"""
    root = Path(a.path)
    # 单资产模式（12-06）：给了 --asset 就只扫匹配件（12 件全扫 10.5s → 约 1~2s）；
    # 没给 / 拼错时只要一份目录名清单，走 asset_dir_names（列目录，不扫账、不读 GLB）。
    if not a.asset:
        print("用法：run.py brief --asset <目录名子串>（如 芦花 / luhua）。现有资产：")
        for name in status_scan.asset_dir_names(root):
            print("  " + name)
        return 2
    doc = status_scan.scan_tree(root, only=a.asset)
    assets = doc["assets"]
    q = a.asset.lower()
    cands = [x for x in assets if q in x["dir"].lower()]
    if not cands:
        print(f"没有匹配「{a.asset}」的资产。现有：")
        for name in status_scan.asset_dir_names(root):
            print("  " + name)
        return 2
    rec = cands[0]
    if len(cands) > 1:
        print(f"(「{a.asset}」匹配 {len(cands)} 个，取 {rec['dir']}，精确些可再指定)")
    # 目录真身（账本搬家 2026-12-04）：hub 根下资产住嵌套仓，`root / rec["dir"]` 拼不出真路径
    # ——旧版据此读 说明.md/.work，资产在 assets/dist 时静默丢「下一步」行（派生层假缺）。
    d = root / (rec.get("dir_path") or rec["dir"])
    if not d.is_dir():
        d = root / rec["dir"]
    print(f"== {rec['dir']} ==")
    ptr = f"S{rec['pointer']}" if rec.get("pointer") is not None else "—"
    _mat = rec.get("material")
    # 权威日记按「权威账本所在树」读（scan_asset 的 rec["diary"]），显示落点在哪本
    _diary = str(rec.get("diary") or (rec["dir"] + "/说明.md")).replace("\\", "/")
    _tag = "成品区" if _diary.startswith("rigcheck-dist/") else ("资源区" if _diary.startswith("rigcheck-assets/") else "")
    # 首屏判定（2026-12-05）：结构过闸 ≠ 可用；形变超线必须与结构判词分列，不再让 PASS 单独出现。
    _vd = rec.get("verdict")
    _df = rec.get("deform") or {}
    if _vd:
        if _df:
            _peak = (f" ｜ 峰值 {_df['peak_mm']:.1f}mm / gate {_df['gate_mm']:.2f}mm"
                     if _df.get("peak_mm") and _df.get("gate_mm") else "")
            print(f"判定: {_vd} ｜ 结构 {rec.get('gate_verdict') or '—'} ｜ "
                  f"形变 {_df['failed_poses']}/{_df['poses_run']} 判坏（{_df['fail_ratio']:.0%}）{_peak}")
        else:
            print(f"判定: {_vd} ｜ 结构 {rec.get('gate_verdict') or '—'} ｜ 形变 未测")
    _st_txt = rec.get("status") or ("素材（已标，不走验收）" if _mat else "—")
    if rec.get("status") and ptr != "—" and (rec.get("pointer") or 0) < 4:
        _st_txt += "（S3 白模闸，非交付判词）"
    print(f"阶段: 说明.md{f'（{_tag}）' if _tag else ''}→{ptr} | asset.json {_st_txt}"
          f" @ {str(rec.get('generated') or '')[:16]}")
    _g = rec.get("stage_gen")
    if _g:
        print(f"生成侧: {_g}（G0 参考图/G1 白模/G2 贴图/G3 焊死/G4 选版入库，ADR-007）"
              "——上面那行是绑定侧 S 指针，两条线独立推进")
    if _mat:
        print(f"素材标记: 有（{_mat.get('reason') or '无原因注记'}，{_mat.get('marked') or '?'} 标）"
              "——NOT_DELIVERED 已消音；出库先 `run.py material --asset ... --remove`")
    _st = rec.get("stage_ledger")
    _ost = rec.get("outfit_stages") or {}
    if _st or _ost:
        parts = [f"主服装={_st or '未固化'}"] + [f"{k}={v or '未固化'}" for k, v in sorted(_ost.items())]
        print("阶段台账: " + " | ".join(parts) + "（files.stage / files.outfits.<服装>.stage，1005 §七之二）")
    _gen = (rec.get("files") or {}).get("gen_obj") or {}
    if isinstance(_gen, dict) and _gen.get("path"):
        print(f"生成源: {str(_gen['path']).replace(chr(92), '/')}（files.gen_obj）")
    chain = " → ".join(f"{v['name']}(S{v['stage']})" for v in rec.get("versions") or [])
    if chain:
        print("版本链: " + chain)
    aj = status_scan.resolve(rec["ledger"]) if rec.get("ledger") else \
        status_scan.ledger_path(d, status_scan.auto_bind_root(d.parent))
    if aj.exists():
        try:
            kl = json.loads(aj.read_text(encoding="utf-8")).get("known_limits") or []
        except Exception as e:  # noqa: BLE001
            # 空列表与「读不出来」打印效果一样（都是不列条目）——后者必须说一句（docs/1037）
            kl = []
            print(f"  （known_limits 读不出：{type(e).__name__}: {e}）")
        if kl:
            print(f"known_limits {len(kl)} 条（重跑 deliver 用 --note 带回，别被洗）:")
            for i, s in enumerate(kl, 1):
                s = " ".join(str(s).split())
                print(f"  {i}. {s[:150]}{'…' if len(s) > 150 else ''}")
    for f in rec["flags"]:
        print(f"[{'红' if f['level'] == 'red' else '黄'}] {f['code']}: {f['msg']}")
    stage = rec.get("pointer") or 0
    _sd = STAGE_DOCS.get(stage, ())
    reads = [str(_sd)] if isinstance(_sd, str) else list(_sd)   # 兜底：值漏尾逗号时也不拆成字符

    seg = next((sg for key, sg in ASSET_SEG if key in rec["dir"]), None)
    if seg:
        reads += [p.stem for p in sorted((root / "docs").glob(f"{seg // 100}[0-9][0-9]*.md"))]
    print("该读: " + (" ".join(reads) if reads else "—"))
    w = d / ".work"
    if w.is_dir():
        # 只扫顶层会把「脚本进子目录」的资产报成 0 个可复用（莲 .work 顶层 0 / 递归 46，
        # 6 个私有子目录）——705 冷启动卡点①的同一族：派生层扫不到 ≠ 没有。限深 2 层。
        items = sorted(str(p.relative_to(w)).replace("\\", "/")
                       for p in w.rglob("*")
                       if p.suffix in (".py", ".md") and len(p.relative_to(w).parts) <= 2)
        subs = [p.name for p in sorted(w.iterdir())
                if p.is_dir() and any(g.suffix in (".py", ".md") for g in p.rglob("*"))]
        print(f".work 可复用 {len(items)} 个（限深 2 层）: " + " ".join(items[:12]) +
              ("…" if len(items) > 12 else "") +
              (f" | 私有子目录 {len(subs)}: " + " ".join(subs[:8]) if subs else ""))

        # 705 冷启动卡点①的机器解法：生成批登记跑没跑过，brief 一眼可见（旧件只列顶层 .py/.md 看不见）
        gj = w / "variants" / "intake.json"
        if gj.is_file():
            print(f"已登记: .work/variants/intake.json（mtime {time.strftime('%m-%d %H:%M', time.localtime(gj.stat().st_mtime))}，"
                  "同包重跑 genintake = no-op；别闷头再来一轮）")
    # 下一步原文取 scan_asset 按权威日记算好的 rec["next_step"]（日记可能住成品区，
    # 拿 d/说明.md 重读会读到生成侧那本）；老读数没这字段才回退本地读。
    nxt = rec.get("next_step") or _next_step_text(d)
    if nxt:
        print("下一步: " + nxt[:160])
    return 1 if any(f["level"] == "red" for f in rec["flags"]) else 0


def cmd_symbols(a) -> int:
    """符号反查：哪个脚本里有这个函数/类/模块（AST，不 import 被执行件）。"""
    argv = ["symbols", a.pattern, "--limit", str(a.limit)]
    if a.doc:
        argv.append("--doc")
    if a.tests:
        argv.append("--tests")
    if a.json:
        argv.append("--json")
    return code_index.main(argv)


def cmd_refs(a) -> int:
    """引用反查：谁 import / 字符串提到 / 台账登记了这个脚本，哪些 docs 引它。"""
    argv = ["refs", a.target, "--root", str(ROOT)]
    if a.json:
        argv.append("--json")
    return code_index.main(argv)


def _cel_artifacts(outdir: Path, stem: str, size: int):
    """cel 迭代图的产物硬检查：文件在、非空、尺寸对（不判观感/配色）。

    迭代图跳过 view_selfcheck（C6 跨视图配色会被 rim/硬色阶打成缺陷），但不能连
    「渲出来了没有」都不查——半张黑图被当成 cel 效果是最容易发生的假绿。
    """
    from glb import glb_uv_peek
    bad = []
    for tag in ("front", "right", "back"):
        f = outdir / f"{stem}_{tag}.png"
        if not f.exists() or f.stat().st_size <= 0:
            bad.append(f"{tag} 缺失/空")
            continue
        w, h = glb_uv_peek.image_size(_read_bytes(f))
        if (w, h) != (size, size):
            bad.append(f"{tag} 尺寸 {w}x{h} ≠ {size}")
    return bad


def _read_bytes(p: Path) -> bytes:
    with open(p, "rb") as f:
        return f.read()


def _cel_manifest(outdir: Path, stem: str) -> list:
    """清单必须是迭代清单：顶层与每条都 acceptance=false（字段随文件走，不靠目录名）。"""
    mp = outdir / "manifest.json"
    if not mp.exists():
        return ["manifest.json 缺失"]
    try:
        doc = json.loads(mp.read_text(encoding="utf-8"))
    except Exception as e:
        return [f"manifest 解析失败：{e}"]
    bad = []
    if doc.get("acceptance") is not False:
        bad.append("顶层 acceptance 不是 false")
    entries = doc.get("entries") or []
    if not entries:
        bad.append("entries 为空")
    for e in entries:
        if e.get("acceptance") is not False:
            bad.append("%s acceptance 不是 false" % e.get("file"))
        if (e.get("extra") or {}).get("mode") != "cel":
            bad.append("%s mode 不是 cel" % e.get("file"))
    return bad


def cmd_shots(a) -> int:
    """标准验收四视图：观感裁定/目检/交付验收的统一输入。--cel 是迭代档，不判验收。"""
    srcs = [x for x in (a.glb, a.obj, a.blend) if x]
    if len(srcs) != 1:
        _die("source 三选一：--glb / --obj / --blend")
    p = Path(srcs[0])
    if not p.exists():
        _die(f"找不到 {p}")
    mode = "cel" if getattr(a, "cel", False) else ("fast" if getattr(a, "fast", False) else "eevee")
    if mode == "cel" and getattr(a, "fast", False):
        _die("模式冲突：--fast（灰模）与 --cel（cel 预览）二选一")
    outdir = Path(a.outdir) if a.outdir else paths.asset_root(
        f"shots_cel_{p.stem}" if mode == "cel" else p.stem)
    import shot as _S0
    outdir = Path(_S0.resolve_outdir(outdir)) if a.outdir else outdir   # 与引擎同口径（仓库根）
    outdir.mkdir(parents=True, exist_ok=True)
    flag = "--glb" if a.glb else ("--obj" if a.obj else "--blend")
    argv = [flag, str(p), "--outdir", str(outdir), "--size", str(a.size)]
    if mode == "cel":
        argv.append("--cel")
    elif mode == "fast":
        argv.append("--fast")
    if getattr(a, "cel_hair", False):
        argv.append("--cel-hair")
    if getattr(a, "front_axis", ""):
        argv.append(f"--front-axis={a.front_axis}")
    if getattr(a, "pose_mode", "as-saved") != "as-saved":
        argv.extend(["--pose-mode", a.pose_mode])
    import shot as _S
    _one = None if mode == "cel" else _S.primary_spec(str(p))
    spec_rows = [_one] if _one else []
    if spec_rows and getattr(a, "pose_mode", "as-saved") != "as-saved":
        _die("--pose-mode rest 目前只支持 legacy shot_turnaround；该资产有 spec，拒绝静默忽略")
    if spec_rows and getattr(a, "front_axis", ""):
        _die("--front-axis 目前只支持 legacy shot_turnaround；该资产有 spec，拒绝静默忽略")
    if spec_rows:
        # 切换：有 spec 就走 spec 引擎（命令与 `shot.py render` 同源，见 shot.spec_argv）
        print("SPEC_ROUTE %s specs=%s → spec 引擎"
              % (p.name, [s.get("name") for s in spec_rows]))
        rc, argv_used = _S.render_specs(spec_rows, str(outdir), a.size)
        r = type("R", (), {"returncode": rc})()
        _by = _S.render_token(argv_used)
        print("SPEC_NO_GRID 当前 spec 路径不产出 grid（由 sheet.py spec 模式提供），"
              "勿因此退回 legacy")
    else:
        r = run_blender(_script("shot_turnaround"), argv, keep=["POSE_MODE", "[WARN]", "ENV_HASH", "FRONT_OVERRIDE", "FRONT_AXIS_BAD"])
        _by = _S.render_token([str(_script("shot_turnaround"))] + argv)   # 由实际命令反推
    try:                                    # 退役读数：这次活是谁执行、有没有 spec 接管
        _hit = _S.record_hit(p, mode=mode, outdir=str(outdir), tag="cmd_shots",
                                 grid=False,  # legacy _grid 已退役；contact 是独立证据
                                 sidecar=(outdir / "pose_sidecar.json").exists(),
                                 rendered_by=_by)
        print(("SPEC_HIT " if _hit["spec_hit"] else "SPEC_BARE ")
              + f"{p.name} specs={_hit['specs']} rendered_by={_hit['rendered_by']} "
              + f"views={_hit['views_emitted']}/{_hit['views_expect']} "
              + ("covered" if _hit["covered"] else "不计 covered"))
    except Exception as _e:                 # 记不上不能挡渲染
        print(f"SPEC_HIT_SKIP {_e}")
    for f in sorted(outdir.glob("*.png")):
        print("  " + str(f))

    # 白模读数：图已落盘，顺手算剪影层读数并落 <stem>_clay.json（只记不改交付裁决）。
    # 钩子挂在这里而不是 deliver：deliver 只有 GLB，没有帧；帧是这条命令产出的。
    try:
        import clayqa as _C
        _cr = _C.measure_dir(str(outdir))
        _cr["columns"] = _C.COLUMNS
        _cj = outdir / f"{p.stem}_clay.json"
        _cj.write_text(json.dumps(_cr, ensure_ascii=False, indent=1), encoding="utf-8")
        _f = ((_cr.get("views") or {}).get("front") or {})
        _s = _f.get("silhouette") or {}
        _fr = _f.get("framing") or {}
        print(f"CLAY 画高 {_fr.get('fill_height_pct')}%｜透光洞 {_s.get('holes')}（{_s.get('hole_area_pct')}%）"
              f"｜连通块 {_s.get('components')}｜灰度 {(_f.get('gray') or {}).get('mean')} → {_cj.name}")
    except Exception as _e:      # 读数不该挡渲染，但必须可见（同 s3gate auto 的教训）
        print(f"CLAY_SKIP {type(_e).__name__}: {_e}")

    if mode == "cel":
        bad = _cel_artifacts(outdir, p.stem, a.size) + _cel_manifest(outdir, p.stem)
        if bad:
            print("CEL_BAD " + "；".join(bad))
            return 2
        print("MANIFEST acceptance=false（顶层 + 全部条目；字段随文件走，不靠目录名）")
        print("ITER_ONLY  --cel 迭代预览：不作验收口径，不跑 view_selfcheck（docs/1108 T6）")

    # N 视图自洽闸（docs/1126）：渲完立即判。--cel 整体跳过（rim/硬色阶会打 C6 配色），
    # 不做「部分降级」——降级阈值混进来，迭代图就会开始被当验收图读。
    def _view_gate() -> int:
        """N 视图自洽闸（docs/1126）：渲完立即判。--cel 整体跳过。返回 gate_rc。"""
        gate_rc = 0
        if r.returncode == 0 and mode != "cel":
            import view_selfcheck as VS
            baseline_edges = None
            bs = getattr(a, "baseline_store", None)
            side_path = outdir / "pose_sidecar.json"
            if not side_path.exists():
                print("SIDECAR_MISS 缺 pose_sidecar.json（渲染脚本未落姿势/相机指纹）")
                if bs:
                    _die("--baseline-store 需要 pose_sidecar.json；拒绝猜 env_hash")
            else:
                side = json.loads(side_path.read_text(encoding="utf-8"))
                if not side.get("pose_hash"):
                    _noarm = side.get("pose_state") == "no_armature"
                    print(("SIDECAR_NOARM 该件无骨架，pose 不适用（env 用 no_armature 占位）"
                           if _noarm else
                           "SIDECAR_BAD pose_hash 空：%s" % side.get("pose_error")))
                    if bs and not _noarm:
                        _die("pose_hash 为空，拒绝登记/比对基线")
                import baseline_store as _B
                env = _B.env_from_sidecar(side)
                ver = _B.major_blender(side.get("blender_version") or "")
                if getattr(a, "env_hash", None) and a.env_hash != env:
                    _die(f"--env-hash 与 sidecar 推导不一致：手传 {a.env_hash} / 推导 {env}")
                a.env_hash = env
                view_sig = _B.view_signature_from_sidecar(side)
                a.view_signature = view_sig
                print(f"ENV_HASH {env} pose={side['pose_hash']} view_sig={view_sig or '-'} res={side['resolution']} "
                      f"engine={side.get('engine')} blender={ver}")
            if bs:
                asset = getattr(a, "asset_id", None) or outdir.name
                doc = _B.load_store(bs)
                baseline_edges = {v: _B.get_entry(doc, asset, v, a.env_hash,
                                                  getattr(a, "view_signature", None))
                                  for v in VS.auto_views(outdir)}
                baseline_edges = {k: v for k, v in baseline_edges.items() if v}
                if not baseline_edges:
                    print(f"BASELINE_MISS asset={asset} env={a.env_hash}（不猜其他 env）")
            gate_rc, rep = VS.run_dir(outdir, baseline_edges=baseline_edges)
            soft = any(c["level"] == "warn" for c in rep["checks"])
            rep["overall"] = "fail" if rep["n_fail"] else ("warn" if soft else "pass")
            rep["gate"] = "hard" if rep["n_fail"] else ("soft" if soft else "pass")
            from datetime import datetime
            rep["generated"] = datetime.now().isoformat(timespec="seconds")
            rep["tool_rev"] = "view_selfcheck"
            # contact 的几何卡只读这份 selfcheck；先落盘，避免 contact_index 再抄一份 views。
            (outdir / "selfcheck.json").write_text(
                json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
            # 视觉证据页：2×2 contact sheet；C6 fail/warn 再加色板
            try:
                import vrt_report as _VR
                sheet_dir = outdir
                try:   # 抬头用资产名而不是临时 outdir 名（图离开会话还得能认出是哪件）
                    _side = json.loads((outdir / "pose_sidecar.json").read_text(encoding="utf-8"))
                    _title = _side.get("source_name") or outdir.name
                except (OSError, ValueError):
                    _title = outdir.name
                rep["contact_sheet_path"] = str(_VR.make_contact_sheet(
                    outdir, sheet_dir, rep["checks"], _title,
                    view_stats=rep.get("views"), geometry_ref=outdir / "selfcheck.json"))
                c6 = next((c for c in rep["checks"] if c.get("id") == "C6"), None)
                if c6 and c6.get("level") in ("fail", "warn"):
                    rep["color_report_path"] = str(_VR.make_palette_panel(outdir, sheet_dir, rep["checks"]))
            except Exception as e:
                print(f"CONTACT_ERROR {e}")
            # VRT 归档：有基线就把四宫格落到 reports/vrt/<asset>/<env_hash>/，并写回 selfcheck
            try:
                c2 = next((c for c in rep["checks"] if c.get("id") == "C2"), None)
                detail = ((c2 or {}).get("values") or {}).get("edge_detail") or {}
                if detail and baseline_edges and getattr(a, "env_hash", None):
                    import vrt_report as _VR
                    vrt_dir = outdir / "vrt" / a.env_hash
                    for view, ent in baseline_edges.items():
                        sd = (ent or {}).get("shots_dir")
                        if sd and Path(sd).is_dir() and view in detail:
                            _VR.make_panel(Path(sd), outdir, vrt_dir, view)
                    rep["vrt_report_path"] = str(vrt_dir)
                    print(f"VRT_REPORT {vrt_dir}")
                c4 = next((c for c in rep["checks"] if c.get("id") == "C4"), None)
                c4_boxes = ((c4 or {}).get("values") or {}).get("boxes") or {}
                if c4 and c4.get("level") in ("fail", "warn") and c4_boxes:
                    import vrt_report as _VR
                    vrt_dir = outdir / "vrt" / "no_baseline"
                    for view, bs in c4_boxes.items():
                        _VR.make_evidence_panel(outdir, vrt_dir, view, bs,
                                                c4.get("summary") or c4.get("msg", ""))
                    rep["vrt_report_path"] = str(vrt_dir)
                    print(f"VRT_REPORT {vrt_dir}")
            except Exception as e:
                print(f"VRT_ERROR {e}")
            print(VS.text(rep))
            (outdir / "selfcheck.json").write_text(
                json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
            # 对外只认这一份：视图 + 姿势 + 自检 + 证据页，全部聚合
            try:
                from shot import shot_manifest as _SM
                sidecar = {}
                sp = outdir / "pose_sidecar.json"
                if sp.exists():
                    sidecar = json.loads(sp.read_text(encoding="utf-8"))
                if getattr(a, "view_signature", None):
                    sidecar["view_signature"] = a.view_signature
                sm_stem = (_one.get("name") if _one else p.stem)
                sm_views = None
                if _one:
                    sm_views = {v: str(outdir / f"{_one['name']}_{v}.png")
                                for v in (_one.get("views") or [])
                                if (outdir / f"{_one['name']}_{v}.png").exists()}
                sm = _SM.build(outdir, sm_stem, a.size, rep, sidecar, views=sm_views,
                               contact_sheet=rep.get("contact_sheet_path"),
                               color_report=rep.get("color_report_path"),
                               vrt=rep.get("vrt_report_path"))
                _SM.write(outdir / "shot_manifest.json", sm)
                print("SHOT_MANIFEST → %s" % (outdir / "shot_manifest.json"))
                # contact 已消费 selfcheck.views；这里做写入时硬断言，audit 只留兜底。
                ci_path = outdir / "contact_index.json"
                if ci_path.exists():
                    ci = json.loads(ci_path.read_text(encoding="utf-8"))
                    for v, info in ((ci.get("info") or {}).get("views") or {}).items():
                        ev = (sm.get("view_evidence") or {}).get(v) or {}
                        for k in ("bbox", "fg_frac", "ncomp"):
                            if k in info and ev.get(k) is not None and info[k] != ev[k]:
                                print(f"CONTACT_EVIDENCE_MISMATCH {v}.{k}: {info[k]!r} != {ev[k]!r}")
                                gate_rc = 2
            except Exception as e:
                print(f"SHOT_MANIFEST_ERROR {e}")
            print("SELFCHECK → %s" % (outdir / "selfcheck.json"))
            if gate_rc == 2:
                return 2
        return gate_rc

    gate_rc = _view_gate()
    if gate_rc == 2:
        return 2
    prev = getattr(a, "diff_prev", "")
    if prev and r.returncode == 0:
        if not Path(prev).is_dir():
            print("DIFF_SKIP 不是目录：%s" % prev)
        else:
            from shot import shot_track
            res = shot_track.compare_dirs(str(outdir), str(prev),
                                          heatmap_dir=str(outdir / "diff"))
            print(shot_track.text(res))
            jp = outdir / "shotdiff.json"
            jp.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
            print("DIFFJSON %s" % jp)
    return gate_rc if gate_rc == 1 else r.returncode


def cmd_glb_export(a) -> int:
    """blend→glb 轻导出（12-04）：只导 glb，不重跑 deliver、不洗 known_limits。

    glb 已从所有仓移除（派生产物），但 gate / glb_probe / shots 全吃 glb。云端或新机
    clone 到 blend 后用本命令就地重建一份，跑完探针即可，台账一个字节不动。
    """
    src = Path(a.blend).resolve()
    if not src.is_file():
        _die(f"[glb-export] 找不到 blend：{src}")
    if src.suffix.lower() != ".blend":
        _die(f"[glb-export] 输入必须是 .blend（不是派生产物 glb）：{src}")
    out = Path(a.out).resolve() if a.out else src.with_suffix(".glb")
    if out == src:
        _die("[glb-export] 输出不能覆盖输入 blend")
    if out.exists() and not a.force:
        _die(f"[glb-export] {out} 已存在（--force 覆盖；默认不碰已有 glb）")
    args = [str(out)]
    if getattr(a, "all_meshes", False):
        args += ["--all"]
    if a.mesh:
        args += ["--mesh", str(a.mesh)]
    if a.arm:
        args += ["--arm", str(a.arm)]
    r = run_blender(_script("glb_export"), args, blend=src, keep=None)
    if r.returncode == 0:
        print(f"[glb-export] 完成：{out}（台账未动）")
    return r.returncode


def _delivery_blends() -> list:
    """成品区 asset.json 的 files.blend 指针 → 路径（缺件的由调用方只提示不中断）。"""
    out = []
    for aj in sorted((ROOT / "rigcheck-dist").glob("*/asset.json")):
        try:
            d = json.loads(aj.read_text(encoding="utf-8"))
        except Exception:
            continue
        f = (d.get("files") or {}).get("blend")
        if f:
            out.append(ROOT / "rigcheck-dist" / f)
    return out


def cmd_skel(a) -> int:
    """骨骼读数：蒙皮骨 rest 与逐件权重落成可 diff 的 JSON（默认 reports/skel/）。

    .blend 二进制，改一根骨和改十根骨在 git 眼里一样；sidecar 只记结构，
    同一 blend 重跑逐字相同，所以 `git diff reports/skel/` 只反映真改动。
    """
    if a.all:
        blends = _delivery_blends()
        if not blends:
            _die("[skel] rigcheck-dist 下没有可用的 files.blend 指针")
    elif a.blend:
        blends = [Path(a.blend).resolve()]
    else:
        _die("[skel] 要 --all 或 --blend <file>")
    rc, last = 0, REPORTS / "skel"
    for src in blends:
        if not src.is_file():
            print(f"  × 缺件（指针指向不存在）：{repo_rel(src)}")
            rc = 1
            continue
        out = Path(a.out).resolve() if (a.out and not a.all) else last / (src.stem + ".skel.json")
        out.parent.mkdir(parents=True, exist_ok=True)
        r = run_blender(_script("skel_readout"), ["--blend", str(src), "--out", str(out)],
                        blend=None, keep=None)
        if r.returncode:
            rc = r.returncode
    if rc == 0:
        print(f"[skel] {len(blends)} 件读数落 {repo_rel(last)}（重跑逐字一致，可直接 diff）")
    return rc


def _overlay_asset_glb(ad: Path):
    """资产目录 → (asset.json 路径, 当前指针 GLB 路径, refs 登记, files.primary_outfit)

    账本可能住成品区（2026-12-03 分层：单一权威 asset.json 在 rigcheck-dist），
    资产根没有就跨根认；指针按账本所在根解析（dist 账本 → dist 相对）。
    **dist 有账就认 dist**：ledger_path 是「own 优先」，搬家过渡期 assets 侧还留着
    旧账副本（todo 7 才 git rm），那份的 `绑定成品/` 指针已随清仓作废——
    overlay 读它 = 恒「指针件不存在」假跳过（2026-12-04 实测 --check 0/0 的根因）。
    """
    if ad.is_dir():
        bind = status_scan.auto_bind_root(ad.parent)
        aj = status_scan.ledger_path(ad, bind)
        if bind is not None:
            dist_aj = Path(bind) / ad.name / "asset.json"
            if dist_aj.is_file():
                aj = dist_aj
    else:
        aj = ad
    if not aj.is_file():
        return None, None, {}, ""
    meta = json.loads(aj.read_text(encoding="utf-8"))
    files = meta.get("files") or {}
    glb = files.get("glb", "")
    primary = files.get("primary_outfit") or files.get("gen_outfit") or ""
    if not glb:
        return aj, None, meta.get("refs") or {}, primary
    if not Path(glb).is_absolute():
        # 指针按账本所在根解析（与 status_scan._resolve_ptr 同一查序）：
        # dist 账本里 files.glb 是 dist 根相对（千恋万花-丛雨/和服/…/x.glb），
        # 账本根 = 账本父的父；老资产根账本则相对扫描根。取第一个真在盘上的。
        ledger_root = aj.parent.parent if ad.is_dir() and aj.parent != ad else ROOT
        cands = [Path(glb), ROOT / glb, (ad / glb) if ad.is_dir() else None,
                 ledger_root / glb,
                 (ledger_root / ad.name / glb) if ad.is_dir() else None]
        hit = next((c for c in cands if c and c.exists()), None)
        glb = str(hit or (ledger_root / glb))
    return aj, glb, meta.get("refs") or {}, primary


def _overlay_ref(ad: Path, refs: dict, explicit: str = "", outfit: str = "",
                 primary_outfit: str = "") -> str:
    """基准立绘的取法顺序：命令行 --ref > 指定服装 refs.outfits.<服装>.character_art
    > files.primary_outfit 对应的服装 refs（主服装在顶层时回退 refs.character_art）
    > asset.json 的 refs.character_art。

    为什么要有登记：基准立绘是**资产的事实**，不是谁在命令行里敲的路径。
    落在 shell 历史里，换个人/换台机器就找不到「当时到底拿哪张图量的」。
    """
    if explicit:
        p = Path(explicit)
        return str(p if p.is_absolute() else (ROOT / p))
    base = ad if ad.is_dir() else ad.parent
    if outfit:
        od = (refs.get("outfits") or {}).get(outfit) or {}
        rel = od.get("character_art") or ""
        return str(base / rel) if rel else ""
    if primary_outfit:
        od = (refs.get("outfits") or {}).get(primary_outfit) or {}
        rel = od.get("character_art") or ""
        if rel:
            return str(base / rel)
        # 主服装常常只在顶层 refs.character_art（docs/716 的合法形状）
        from rigcheck_util import implicit_main_outfit
        if implicit_main_outfit(refs, str(base)) == primary_outfit:
            rel = (refs or {}).get("character_art", "")
            return str(base / rel) if rel else ""
    rel = (refs or {}).get("character_art", "")
    if not rel:
        return ""
    return str(base / rel)


def _overlay_run(glb: str, ref: str, outdir: Path, view: str = "front",
                 front: str = "") -> tuple:
    """跑一次叠加，返回 (returncode, 读数 dict 或 None, 打印行)

    view=front|back：白模背板对照入口（docs/223）；front=±X/±Y 手工登记正面轴，
    不给则工具自判（骨架件走脚趾骨、白模走几何判据，低置信拒出数）。
    默认 front 时输出文件名不变（ref_overlay_<stem>.json），--check/--all 兼容。
    """
    p = Path(glb)
    tag = p.stem if view == "front" else f"{p.stem}_{view}"
    out_png = outdir / f"ref_overlay_{tag}.png"
    out_json = outdir / f"ref_overlay_{tag}.json"
    cmd = ["--model", str(p), "--ref", str(ref), "--out", str(out_png),
           "--json", str(out_json), "--view", view]
    if front:
        cmd += ["--front", front]
    res = run_py("ref_overlay", cmd, label="ref_overlay")
    data = None
    if out_json.is_file():
        try:
            data = json.loads(out_json.read_text(encoding="utf-8"))
        except ValueError:
            data = None
    if res.returncode == 0 and out_png.is_file() and data:
        annotate_cells(out_png, [], note="IoU=%.4f · 长宽比=%.4f · 躯干带误差 均%.1f%%/峰%.1f%%" % (
            data.get("iou", 0.0), data.get("aspect_ratio_model_over_ref", 0.0),
            data.get("torso_width_err_mean", 0.0) * 100.0,
            data.get("torso_width_err_max", 0.0) * 100.0), pos="top")
    return res.returncode, data, (res.stdout or "")


def _sha16(path) -> str:
    from rigcheck_util import sha256_of
    return sha256_of(path, short=16) or ""


def cmd_overlay(a) -> int:
    """设定图正视图 叠 模型正视图：轮廓对照 + 辅助读数（**不进闸门**，见 docs/127）"""
    if getattr(a, "outfit", "") and (a.check or a.all):
        _die("--outfit 只用于单资产/单件叠加；--check/--all 按各资产主服装基准")
    outdir = Path(a.outdir) if a.outdir else REPORTS
    outdir.mkdir(parents=True, exist_ok=True)

    # ---- 只查新鲜度：不重渲，看现有读数还作不作废（纯读文件，不开 Blender）----
    if a.check:
        import ref_overlay as _ro
        cur_tool = _ro._tool_version()
        rows, seen = [], set()
        # 账本搬家（2026-12-03）：资产目录住 rigcheck-assets / rigcheck-dist，主仓根 iterdir
        # 够不着（实测 --check 恒 0/0「无过期读数」= 假绿）。改走候选根枚举、按名去重。
        for base in asset_dir_candidates(ROOT):
            for ad in sorted(base.iterdir()):
                if not ad.is_dir() or ad.name in seen or ad.name.startswith(("_", ".")):
                    continue
                seen.add(ad.name)
                aj, glb, refs, primary = _overlay_asset_glb(ad)
                if aj is None or not glb or not Path(glb).exists():
                    continue
                ref = _overlay_ref(ad, refs, "", primary_outfit=primary)
                jf = REPORTS / f"ref_overlay_{Path(glb).stem}.json"
                if not jf.is_file():
                    rows.append((ad.name, "无读数", "还没量过"))
                    continue
                try:
                    d = json.loads(jf.read_text(encoding="utf-8"))
                except ValueError:
                    rows.append((ad.name, "读数损坏", str(jf)))
                    continue
                why = []
                if d.get("glb_sha256") and d["glb_sha256"] != _sha16(glb):
                    why.append("交付件已换")
                if d.get("ref_sha256") and ref and Path(ref).exists() and d["ref_sha256"] != _sha16(ref):
                    why.append("基准立绘已换")
                if d.get("tool_version") and d["tool_version"] != cur_tool:
                    why.append(f"工具已变({d['tool_version']}→{cur_tool})，跨版本读数不可比")
                rows.append((ad.name, f"IoU {d.get('iou')}", "、".join(why) if why else "FRESH"))
        print("== 设定图叠加 读数新鲜度 ==")
        for n, v, w in rows:
            print(f"{n:<26}{v:<12}{w}")
        fresh = [r for r in rows if r[2] == "FRESH"]
        stale = [r for r in rows if r[2] not in ("FRESH", "还没量过")]
        none = [r for r in rows if r[2] == "还没量过"]
        print("\n" + f"{len(fresh)}/{len(rows)} 件读数新鲜"
              + (f"；{len(stale)} 件过期 → 重跑 `run.py overlay --all`" if stale else "；无过期读数"))
        if none:
            print(f"     另有 {len(none)} 件没量过：" + "、".join(r[0] for r in none))
        return 1 if stale else 0

    # ---- 全树刷一遍：登记了基准立绘的件都重测，并标出「读数已过期」的 ----
    if a.all:
        rows, skips, seen = [], [], set()
        # 同 --check（2026-12-04）：主仓根 iterdir 够不着嵌套仓里的资产目录，
        # 走候选根枚举、按名去重；ref 路径改 repo_rel（账本/立绘可能指 dist 根）。
        for base in asset_dir_candidates(ROOT):
            for ad in sorted(base.iterdir()):
                if not ad.is_dir() or ad.name in seen or ad.name.startswith(("_", ".")):
                    continue
                seen.add(ad.name)
                aj, glb, refs, primary = _overlay_asset_glb(ad)
                if aj is None or not glb:
                    continue
                if not Path(glb).exists():
                    skips.append((ad.name, f"指针件不存在 {glb}"))
                    continue
                ref = _overlay_ref(ad, refs, "", primary_outfit=primary)
                if not ref or not Path(ref).exists():
                    skips.append((ad.name, "没登记基准立绘（asset.json 的 refs.character_art）"))
                    continue
                rc, data, out = _overlay_run(glb, ref, outdir)
                if rc != 0 or not data:
                    last = [x for x in out.splitlines() if x.strip()][-1:] or ["（无输出）"]
                    skips.append((ad.name, f"拒出数/失败：{last[0][:70]}"))
                    continue
                cur = _sha16(glb)
                stale = bool(cur and data.get("glb_sha256") and cur != data["glb_sha256"])
                rows.append({"asset": ad.name, "iou": data.get("iou"),
                             "torso_mean": data.get("torso_width_err_mean"),
                             "torso_max": data.get("torso_width_err_max"),
                             "aspect": data.get("aspect_ratio_model_over_ref"),
                             "pad": data.get("canvas_pad_px"), "clipped": data.get("model_clipped"),
                             "tool_version": data.get("tool_version"),
                             "glb_sha256": data.get("glb_sha256"), "glb_sha256_now": cur,
                             "stale": stale, "ref": repo_rel(ref)})
        print("== 设定图叠加 全树刷新 ==")
        print(f"{'资产':<14}{'IoU':>7}  {'躯干均/峰':>12}  {'长宽比':>7}  {'补白':>6}  状态")
        for r in rows:
            st = "STALE(文件已换)" if r["stale"] else "OK"
            print(f"{r['asset']:<14}{r['iou']:>7.4f}  {r['torso_mean']*100:>5.1f}%/{r['torso_max']*100:>4.1f}%  "
                  f"{r['aspect']:>7.3f}  {r['pad']:>6}  {st}")
        for n, why in skips:
            print(f"{n:<14}{'—':>7}  {'—':>12}  {'—':>7}  {'—':>6}  跳过：{why}")
        summ = {"date": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "rows": rows, "skipped": [{"asset": n, "reason": w} for n, w in skips]}
        (outdir / "ref_overlay_all.json").write_text(
            json.dumps(summ, ensure_ascii=False, indent=2), encoding="utf-8")
        print("\n汇总 → " + str(outdir / "ref_overlay_all.json"))
        return 0

    glb = a.glb
    ad = Path(a.asset) if a.asset else None
    if ad is not None:
        aj, auto_glb, refs, primary = _overlay_asset_glb(ad)
        if aj is None:
            _die(f"找不到 {aj}")
        if not glb:
            if not auto_glb:
                _die(f"{aj} 里没有 files.glb")
            glb = auto_glb
            print(f"指针件: {glb}")
        if not a.ref and (a.outfit or not a.glb):
            a.ref = _overlay_ref(ad, refs, "", a.outfit, primary)
            if a.outfit and not a.ref:
                _die(f"asset.json 的 refs.outfits.{a.outfit}.character_art 未登记")
            if a.outfit:
                print(f"服装基准: {a.outfit} → {a.ref}")
    if not glb:
        _die("需要 --glb 或 --asset")
    p = Path(glb)
    r = Path(a.ref) if a.ref else None
    if not p.exists():
        _die(f"找不到 {p}")
    if not r or not r.exists():
        hint = "asset.json 的 refs.character_art"
        if a.outfit:
            hint = f"asset.json 的 refs.outfits.{a.outfit}.character_art"
        _die(f"需要 --ref（单张竖版立绘/设定图），或先在 {hint} 里登记")
    rc, data, out = _overlay_run(str(p), str(r), outdir,
                                 view=getattr(a, "view", "front") or "front",
                                 front=getattr(a, "front", "") or "")
    for ln in out.splitlines():
        print(ln)
    return rc


def cmd_pkgcheck(a) -> int:
    """「干净环境能装能跑」自检：pyproject/入口/样例/README 命令是否一致。"""
    from core.pkgcheck import main as pkg_main
    argv = (["--json"] if getattr(a, "json", False) else []) + (["--venv"] if getattr(a, "venv", False) else [])
    return pkg_main(argv)


def cmd_quickcheck(a) -> int:
    """单模型零配置体检：实现体在 core/quickcheck.py（纯 Python，不开 Blender）。

    与 `budget`/`rigfit` 的区别只有一条：**输入是单个模型文件，不是资产目录**——
    判据仍走 glb_gate 与 BUDGET_TIERS，不在这里另立阈值。
    """
    from core.quickcheck import check as _qc_check
    return _qc_check(a.model, a.target, a.out or None, bool(a.json), bool(a.strict))


def cmd_rigfit(a) -> int:
    """绑前适配度预检：判定与动作清单来自实测墙（详见 rigfit.py 头注）。"""
    import rigfit
    p = Path(a.path)
    if not p.exists():
        _die(f"找不到 {p}")
    rows, verdict, header = rigfit.fit(str(p), a.bones or None, a.tier)
    print(rigfit.render(rows, verdict, header))
    if getattr(a, "json", ""):
        write_json(a.json, {
            "tool": "rigfit", "file": repo_rel(p), "tier": a.tier,
            "tool_rev": rule_rev("rigfit"),
            "verdict": verdict, "header": header,
            "rows": [{"level": lv, "title": title, "detail": detail, "action": action}
                     for lv, title, detail, action in rows],
            "blocked": sum(1 for lv, *_ in rows if lv == "BLOCKED"),
            "warn": sum(1 for lv, *_ in rows if lv == "WARN"),
        })
        print(f"\nJSON 落盘：{a.json}")
    return 1 if verdict == "BLOCKED" else 0


def cmd_s3gate(a) -> int:
    """S3 白模体检总判定：三数+逐件+UV+预算一条链，pass/fail 进退出码与 JSON。
    人工出口（目视/参考图对照）由工具点名提示，不冒充判完（s3-inspection §对照闸）。"""
    import s3gate
    p = Path(a.path)
    if not p.exists():
        _die(f"找不到 {p}")
    argv = [str(p)] + (["--json", str(Path(a.json).resolve())] if a.json else [])
    if getattr(a, "bind_intent", "bind") == "static":
        argv += ["--bind-intent", "static"]
    # 结构层（S3GATE_REV=3）：flag 不转发 = 文档写的命令跑不通，所以这两条必须直通
    if getattr(a, "require_structure", False):
        argv += ["--require-structure"]
    if getattr(a, "accept_struct", ""):
        argv += ["--accept-struct", a.accept_struct]
    return s3gate.main(argv)


def cmd_objface(a) -> int:
    """白模朝向判据（无骨架件进门侧，纯 Python；--render 拉 Blender 出两候选图）。"""
    import obj_facing
    p = Path(a.path)
    if not p.exists():
        _die(f"找不到 {p}")
    return obj_facing.main([str(p)] + (["--json"] if a.json_out else [])
                           + (["--mode", a.mode]) + (["--render", str(Path(a.render).resolve())] if a.render else []))


def cmd_loops(a) -> int:
    """关节带布线体检（002 §三「≥3 圈循环边」的可测化，纯 Python）。"""
    import joint_loops
    p = Path(a.path)
    if not p.exists():
        _die(f"找不到 {p}")
    args = [str(p)]
    if a.json:
        args += ["--json", str(Path(a.json).resolve())]
    if a.assume_apose:
        args += ["--assume-apose"]
    return joint_loops.main(args)


def cmd_objdiff(a) -> int:
    import obj_diff
    for p in (a.a, a.b):
        if not Path(p).exists():
            _die(f"找不到 {p}")
    if getattr(a, "json", None):   # 142/E1d：viewer F2 变体页读机读版
        rep = obj_diff.diff_json(a.a, a.b)
        out = Path(a.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"json → {out}")
        return 0
    print(obj_diff.diff(a.a, a.b))
    return 0


def cmd_viewselfcheck(a) -> int:
    """N 视图自洽闸（跨视角，不渲图）：标定/剖面/镜像/连通块/反重复/色域。"""
    import view_selfcheck as V
    argv = (["--shots", a.shots] if a.shots else ["--map", a.map])
    if getattr(a, "json", None):
        argv += ["--json", a.json]
    if getattr(a, "strict", False):
        argv += ["--strict"]
    if getattr(a, "bg_tol", 12) != 12:
        argv += ["--bg-tol", str(a.bg_tol)]
    if getattr(a, "palette_min", None) is not None:
        argv += ["--palette-min", str(a.palette_min)]
    for k in ("baseline_store", "asset_id", "env_hash"):
        v = getattr(a, k, None)
        if v:
            argv += ["--" + k.replace("_", "-"), str(v)]
    return V.main(argv)


def cmd_shotdiff(a) -> int:
    """两张同帧 PNG 的数值差报告（只报变化，不进闸门；docs/1007 §5.1）。"""
    from shot import shot_diff
    for p in (a.a, a.b, getattr(a, "mask", None)):
        if p and not Path(p).exists():
            _die(f"找不到 {p}")
    rep = None
    try:
        rep = shot_diff.report(a.a, a.b, a.same_frame_px, a.over, a.mask)
    except Exception as e:
        print("INPUT_ERROR %s" % e)
        return 2
    print(shot_diff.text(rep))
    if getattr(a, "heatmap", None):
        try:
            h = shot_diff.heatmap(a.a, a.b, a.heatmap, a.over)
            print("HEATMAP %s hot=%d mild=%d" % (h["heatmap"], h["hot_px"], h["mild_px"]))
        except Exception as e:
            print("HEATMAP_ERROR %s" % e)
    if getattr(a, "json", None):
        out = Path(a.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"json → {out}")
    return 3 if rep["verdict"] == "INVALID_FRAME" else 0


def cmd_docslint(a) -> int:
    if getattr(a, "fix", False):
        return _docslint_body(a)      # --fix 会写盘，不缓存
    return _gate("docslint", a, lambda: _docslint_body(a))


def _docslint_body(a) -> int:
    import docs_lint
    root = Path(a.path)
    if getattr(a, "fix", False):
        n = docs_lint.fix_links(root / "docs")
        print(f"docslint --fix：清单条目链接化 {n} 行" + ("（已是链接，无改动）" if n == 0 else ""))
    problems, infos = docs_lint.lint(root)
    for p in problems:
        print("× " + p)
    for i in infos:
        print("· " + i)
    print(f"\ndocs-lint：{len(problems)} 个问题 / {len(infos)} 条提醒")
    return 1 if problems else 0


def cmd_dead_evidence(a) -> int:
    """死证据指针存量债清单（R36，2026-12-02）——docslint 第 ⑤ 条的销账视角。

    docslint 报的是「哪条死链没销」，这个命令报的是「**每条死链销到哪一步了**」：
    已自陈 / 未自陈 / 在不在基线。销账两条路：改指活着的等价读数，
    或正文自陈「已出库/已转述」（措辞白名单 `docs_lint.RE_SELF_DECLARED`）。

    退出码 1 = 还有未自陈的死链（还有债没销）。
    """
    import dead_evidence_report
    return dead_evidence_report.main(["--root", str(a.path)] +
                                      (["--json"] if getattr(a, "json", False) else []))


def cmd_toollint(a) -> int:
    return _gate("toollint", a, lambda: _toollint_body(a))


_PROV_PATTERNS = {"toollint": ("_rigcheck/*.py", "docs/016-*.md"),
                  "critique": ("_rigcheck/reports/critique/*.json", "_rigcheck/critique_log.py")}


def _provenance_record(root: Path, consumer: str, mode: str) -> dict:
    """一次判定的输入来源：整份 digest + 三种读数差异（工作树/索引/HEAD）。

    为什么必须给差异：本机读工作树、CI 读干净检出，两边都绿不代表读的是同一批字节
    （2026-12-15 两次假绿就是这个）。差异为 0 才允许把本机结论当 CI 结论。
    """
    import input_provenance as IP
    rels = IP.corpus(root, list(_PROV_PATTERNS[consumer]))
    prov = IP.bulk_stamp(root, rels, mode)
    dm = IP.diff_modes(root, rels)
    prov["consumer"] = consumer
    prov["divergence"] = dm
    return prov


def _print_provenance(prov: dict) -> None:
    dm = prov["divergence"]
    pairs = " / ".join("%s:%d" % (k, v["count"]) for k, v in dm["pairs"].items())
    print("来源：%s 读模式=%s 输入=%d digest=%s；三读数差异 %s（%s）"
          % (prov["consumer"], prov["mode"], prov["count"], prov["digest"], pairs,
             "可比" if dm["comparable"] else "不可比"))


def _toollint_body(a) -> int:
    """工具索引覆盖率：`_rigcheck/*.py` 是否都在 `docs/016-*.md` 正文里挂过一行。

    为什么要机器查：016 自称「全量索引」，但写出当天就有 11 个新工具没进表——
    人肉维护的索引一旦过期，新工具就等于不存在（没人找得到它）。
    以 stem 做整词匹配（`ref_overlay` 不会因 `ref_overlay_render` 出现而蒙混过关）。
    """
    # 三条规则实现见 toollint.py（索引 / Blender 路径旁路 / 薄壳副本；R9-F4/F7 落地）
    import toollint
    root = Path(a.path).resolve()
    here = root / "_rigcheck"
    if not here.is_dir():
        here = HERE
    rc = toollint.run(root, here)
    mode = getattr(a, "read_mode", None) or "worktree"
    prov = _provenance_record(root, "toollint", mode)
    _print_provenance(prov)
    out = getattr(a, "provenance_out", None)
    if out:
        Path(out).write_text(json.dumps({"consumer": "toollint", "rc": rc, "provenance": prov},
                                        ensure_ascii=False, indent=1), encoding="utf-8")
        print("来源指纹：%s" % out)
    return rc


def cmd_docdup(a) -> int:
    """文档近重复检测：同一结论带数字养在 N 处（与 docgen「数字只活在一处」互补）。

    为什么需要：docs 是知识库，重复养两份 = 每篇多一处要同步维护的副本，
    手抄数字会漂。真正值得报的不是阶段指针样板（AGENTS 本来就要求手写固定格式），
    而是一个编号文档几乎整个被另一个复制——独立复现记录不算（AGENTS 鼓励，
    400↔600 那对 containment 才 5%，默认阈值 40% 不命中）。"""
    import docdup
    root = Path(a.path).resolve()
    problems, infos = docdup.lint(root, include_notes=a.include_notes,
                                  contain_pct=a.contain_pct, min_sent=a.min_sent)
    for p in problems:
        print("× " + p)
    for i in infos:
        print("· " + i)
    print(f"\ndoc-dup：{len(problems)} 个问题 / {len(infos)} 条提醒")
    return 1 if problems else 0


def cmd_topoflow(a) -> int:
    """布线规则度（只读，不开 Blender）。

    与 defect_inv 分工：那边管「有没有缺陷」（非流形/绕向/退化/自交/壁厚），
    这边管「线布得好不好」（四边面翻转、奇异点连片、相邻面面积比、边长 CV）。
    同一件可以缺陷全 0 而布线全烂——那批件此前没有探针覆盖。
    门槛全在 rigcheck_util（SINGULAR_CLUSTER_MAX 等），本命令不留常数。
    """
    import topo_flow
    argv = list(a.mesh)
    if getattr(a, "json_out", None):
        argv += ["--json", a.json_out]
    if getattr(a, "ref", None):
        argv += ["--ref", a.ref]
    if getattr(a, "tree", None):
        argv += ["--tree", a.tree]
    return topo_flow.main(argv)


def cmd_dedup(a) -> int:
    """统一查重入口：一条命令聚合三层重复/该动手信号（只读、不阻断）。

    为什么单列命令而不塞进 doctor：查重结果是「信息提示」，重复文件 81MB 是历史事实，
    塞进 doctor 会让提交前体检永远红（假红灯，与 layout 1327 条同病）。这里只读聚合、
    退出码恒 0，给人看的是「该动手清单」，不是门禁。

    三层：① 文件级内容重复（file_dedup，给去留建议）② 文档结论重复（docdup）
          ③ 接手「这活干过没」/ 悬空引用（status.json 现成读数，不重跑 status 写盘）。
    """
    import file_dedup as fd
    import docdup as dd

    root = Path(a.path).resolve()
    print("═" * 64)
    print("统一查重 dedup（只读 · 不阻断 · 退出码恒 0）")
    print("═" * 64)

    # ① 文件级
    fd_data = fd.scan(root, min_size_kb=a.min_size_kb)
    json_path = Path(a.json_out) if getattr(a, "json_out", None) else REPORTS / "dedup_files.json"
    try:
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(json.dumps(fd_data, ensure_ascii=False, indent=2),
                             encoding="utf-8")
    except OSError as e:
        print(f"  · 读数落盘失败（不影响查重）：{e}")
    print(f"\n【① 重复文件】{len(fd_data['groups'])} 组 / 白占 "
          f"{fd_data['waste_bytes']/1024/1024:.1f}MB"
          f"（≥{fd_data['min_size_kb']}KB，已排除第三方/快照/缓存）")
    if fd_data["groups"]:
        print(fd.format_report(fd_data, top=a.top))
    else:
        print("  ✅ 无重复文件")

    # ② 文档级
    if a.skip_docs:
        print("\n【② 文档结论重复】（--skip-docs 跳过）")
    else:
        problems, infos = dd.lint(root, include_notes=a.include_notes)
        print(f"\n【② 文档结论重复】{len(problems)} 个问题 / {len(infos)} 条提醒")
        for p in problems[:a.top]:
            print("  × " + p)
        for i in infos:
            print("  · " + i)

    # ③ 接手级：读现成 status.json（不重跑，避免写盘）；--refresh-status 才重跑
    if a.refresh_status:
        cmd_status(a, json_out=None)
    sp = REPORTS / "status.json"
    print("\n【③ 接手查重 / 悬空引用】")
    if not sp.exists():
        print("  · 无 status.json，先跑 run.py status .（或加 --refresh-status）")
    else:
        try:
            sj = json.loads(sp.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            print(f"  · status.json 读失败：{e}")
        else:
            # red/yellow 在 status.json 里是计数(int)，md_dangling 是 list——别对 int 取 len
            def _cnt(v):
                return v if isinstance(v, int) else len(v or [])

            red = sj.get("red", 0)
            yellow = sj.get("yellow", 0)
            dangling = sj.get("md_dangling") or []
            print(f"  · 红 {_cnt(red)} / 黄 {_cnt(yellow)} / 文档悬空引用 {_cnt(dangling)}")
            for d in (dangling[:a.top] if isinstance(dangling, list) else []):
                if isinstance(d, dict):
                    miss = (d.get("misses") or [{}])[0].get("ref", "?")
                    print(f"    - {d.get('md', '?')}: {miss}"[:120])
                else:
                    print("    - " + str(d)[:110])

    # 汇总：只列 A 级（敢删的）为「该动手」，其余交人工
    agrade = [g for g in fd_data["groups"] if g["grade"] == "A"]
    print("\n" + "═" * 64)
    print(f"汇总：文件重复 {len(fd_data['groups'])} 组（其中 A 级可清理 {len(agrade)} 组）/ "
          f"白占 {fd_data['waste_bytes']/1024/1024:.1f}MB"
          f"　← 本命令不删任何文件，删前逐条确认")
    return 0


def cmd_step(a) -> int:
    args = [a.blend, a.json_out] if a.json_out else [a.blend]
    p = run_blender("boundary_step.py", args, blend=a.blend, label="step")
    return 0 if p.returncode == 0 else 2


def cmd_health(a) -> int:
    args = [a.src] + (["--json", a.json_out] if a.json_out else []) + (["--dup", str(a.dup)] if a.dup else [])
    p = run_blender("mesh_health.py", args, label="health")
    return 0 if p.returncode == 0 else 2


def cmd_table(a) -> int:
    if getattr(a, "write", False):
        return _table_body(a)         # --write 重写文档，不缓存
    return _gate("table", a, lambda: _table_body(a))


def _pending_docs(root: Path) -> list:
    """盘上相对 HEAD 有改动/新增的 docs 文稿（只用于提示两遍陷阱，不参与渲染）。"""
    import subprocess
    try:
        out = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--", "docs"],
                             capture_output=True, timeout=20).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return []
    rows = [ln[3:].strip().strip('"') for ln in out.splitlines() if ln.strip()]
    return [r for r in rows if r.endswith(".md")]


def _table_body(a) -> int:
    """手写文档里的「机器可导出片段」生成 / 校验（docgen）。

    为什么需要：文档全是手写 markdown，但其中「各资产现状表」「工具计数」
    这类内容本来就能从 status.json / 目录扫导出。手抄的结果已经漂了
    （016 标题写 92 个脚本、README 两处写 72 工具、根 README 写 89 个探针）。
    改成 `<!-- auto:xxx -->` 生成块后，漂了会被 doctor 拦下。

    --write 直接重写；--check 只报（doctor 走这条）。
    **真源塌缩时两者都不动块**（docs/720 §七）：台账/UV 读数被删后现算会变成空表，
    照写就把文档证据洗掉——所以默认拒写并点名，要覆盖得显式 `--allow-shrink`。
    """
    import docgen
    root = Path(a.path).resolve()
    if getattr(a, "write", False):
        only = getattr(a, "only", None)
        n, skipped = docgen.write(root, allow_shrink=bool(getattr(a, "allow_shrink", False)),
                                  only=only)
        print(f"\ntable --write：重写 {n} 个文档" + (f"（only={'/'.join(only)}）" if only else ""))
        for s in skipped:
            print(f"  跳过（真源塌缩）: {s}")
        if skipped:
            print("  → 确认是「读数被删」还是「资产退役」；退役才加 `--allow-shrink` 重跑")
        # 一条命令收口：生成块重写后，散文里的旧脚本名也一起改到族路径。
        # 拆成两条命令时谁先谁后都会互相打回（2026-12-12 实测：修 159 处 → table 重生成
        # → 又 9 处，因为兄弟在两步之间又搬了一族）。搬族是常态，就别让人记顺序。
        if getattr(a, "skip_pointer", False):
            print("docs 指针：按 --skip-pointer 跳过（散文旧名重写实测常 0 处）")
        else:
            try:
                import docs_pointer_fix as _dpf
                moved = _dpf.table()
                ch, occ = _dpf.run(root / "docs", moved, write=True)
                if ch:
                    print(f"docs 指针：顺带改了 {ch} 个文件（{occ} 处旧名）")
            except Exception as e:            # 指针同步失败不该吃掉生成块的结果
                print(f"docs 指针：跳过（{type(e).__name__}: {e}）")
        # 两遍陷阱：INDEX 只描述 HEAD，盘上未提交的新文档永远进不去索引，
        # 而 docslint 同时判「未收录」。把沉默的红提前说清，别让人靠踩坑记住顺序。
        pend = _pending_docs(root)
        if pend:
            print(f"docs 同时提示：{len(pend)} 篇 docs 有盘上改动/新增未提交"
                  f"（如 {pend[0]}）——INDEX 只描述 HEAD，先 commit 再跑一遍 --write")
        return 1 if skipped else 0
    problems, infos = docgen.check(root, only=getattr(a, "only", None))
    for p in problems:
        print("× " + p)
    for i in infos:
        print(i)
    print(f"\ntable-check：{len(problems)} 个过期/不一致生成块")
    return 1 if problems else 0


def cmd_magnitude(a) -> int:
    """形变量级报告项（docs/738 方案 B / R39-F2）：峰值 / 超线边 / 每千面 + 同资产回归。

    只出报告，不改交付结论（不新增硬红闸）。给 magnitude.py 一个 `run.py` 入口——
    此前它只有 `python _rigcheck\\magnitude.py` 直跑，按「run.py 命令表是唯一入口清单」
    等于不存在（R40 复核发现的缺口）。
    """
    from magnitude import main as _magnitude_main
    argv = []
    if getattr(a, "asset", None):
        argv += ["--asset", a.asset]
    if getattr(a, "json_out", None):
        argv += ["--json", a.json_out]
    return _magnitude_main(argv)


def cmd_critique(a) -> int:
    """锐评结论台账校验（critique_log）。

    锐评的结论必须落在**预先声明**的主题域里、三档之一、挂得住证据，
    否则下一轮就没人知道当初提过什么、实现了没有。
    """
    import critique_log
    import input_provenance as IP
    root = Path(a.path).resolve()
    problems, infos = critique_log.check(root)
    for i in infos:
        print("· " + i)
    for p in problems:
        print("× " + p)
    mode = getattr(a, "read_mode", None) or "worktree"
    prov = _provenance_record(root, "critique", mode)
    print(f"\ncritique-check：{len(problems)} 个问题")
    _print_provenance(prov)
    if getattr(a, "provenance_out", None):
        Path(a.provenance_out).write_text(
            json.dumps({"consumer": "critique", "rc": 1 if problems else 0,
                        "problems": len(problems), "provenance": prov},
                       ensure_ascii=False, indent=1), encoding="utf-8")
        print("来源指纹：%s" % a.provenance_out)
    # 棘轮门槛：没有来源、来源变了、或拿工作树的绿去当 CI 基线 —— 一律不采纳
    if getattr(a, "baseline", None):
        base = json.loads(Path(a.baseline).read_text(encoding="utf-8"))
        base_rels = IP.corpus(root, list(_PROV_PATTERNS["critique"]))
        ok, why = IP.accept_baseline(root, base.get("provenance") or {},
                                     require_mode=mode, rels=base_rels)
        for w in why:
            print(("· " if ok else "× ") + w)
        if not ok:
            print("\ncritique 棘轮：拒绝采纳该基线为证据")
            return IP.UNJUDGED
        print("critique 棘轮：基线来源一致，可作为对比基准")
    return 1 if problems else 0


def cmd_serve(a) -> int:
    """资产控制台正式启动（R13-F10）：入口原先是裸脚本路径 `python _rigcheck\\viewer_serve.py`，
    收进编排器后 run.py 的命令表就是唯一入口清单，版本/契约检查也有落点。"""
    import viewer_serve
    # 操作日记落盘（155）：暗失败高危项全部只在服务端可观测，不落盘窗口一关证据就没。
    log = a.log
    if log is None:
        log = os.path.join(HERE, "reports", "serve.log")
    elif log.lower() == "none":
        log = None
    return viewer_serve.main(a.port, log) or 0


_RE_JS_FETCH = re.compile(r"""fetch\(\s*['"][^'"]*?/api/([a-z0-9\-]+)""")
# 194：前端也经 cachedJson('表','键','/api/x?…') 与模板串间接取数（obj-three/refimgs/critique 都是），
# 只认 `fetch(` 会把它们在「后端未被前端调用」里误报，更要命的是拼错的 URL 静默漏判。
# 名字后面允许 `?` 或直接闭合引号（覆盖 '/api/x' 、"/api/x" 、`/api/x?dir=` 三种写法）。
_RE_JS_API_LITERAL = re.compile(r"""['"`]/api/([a-z0-9\-]+)(?=[?'"`])""")
_RE_PY_ROUTE = re.compile(r"""p == ["']/api/([a-z0-9\-]+)["']""")
# 12-05 把 8 个 POST 端点搬进 `_POST_ROUTES` 字典派发后，只扫 `p == '/api/x'` 的旧正则
# 会把它们全判成「前端调用但后端没有」——契约闸自己先瞎了。字典键 + `_post_*` 值一起认。
_RE_PY_ROUTE_DICT = re.compile(r"""["']/api/([a-z0-9\-]+)["']\s*:\s*_post_""")
_RE_TESTID = re.compile(r"""data-testid=["']([^"']+)["']|setAttribute\(\s*['"]data-testid['"]\s*,\s*['"]([^"']+)['"]""")
_RE_URLPARAM = re.compile(r"""\b[qp]\.(?:get|set|delete)\(['"]([a-z_]+)['"]""")


def _testids(text: str) -> list:
    """抽出页面里出现的全部 data-testid（两种写法都算：
    HTML 字面量 data-testid="x" 与 DOM API setAttribute('data-testid','x')）。"""
    return [(m.group(1) or m.group(2)) for m in _RE_TESTID.finditer(text)]


def _viewer_js_text() -> str:
    """查看器前端 JS 全部来源合并文本（app.js + defect_viewer/js/*.js）。
    拆分批次（2026-11-30，docs/166 后续）把代码外提进 js/ 子模块后，
    契约闸的 grep 面必须跟着覆盖全源——否则代码一搬就误判红。
    testid 字面量/生成点、URL 参数读写、fetch 端点、__V 与 snapshot、
    a11y 键盘与 js_patterns 五类证据都按「恰好出现在任一源」认定。"""
    d = HERE / "defect_viewer"
    parts = []
    if (d / "app.js").exists():
        parts.append((d / "app.js").read_text(encoding="utf-8", errors="replace"))
    for p in sorted((d / "js").glob("*.js")):
        parts.append(p.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(parts)


def _run_viewer_contract() -> int:
    """查看器前后端契约闸门（R13-F10）：前端 fetch 的 /api/* 必须都在 viewer_serve 里实现。
    缺端点=前端静默拿到 404/undefined（R12-F5 的「源码有、跑起来没有」同族）；
    后端多出来的端点只告警，不判红。"""
    py = HERE / _script("viewer_serve")
    js_all = _viewer_js_text()
    if not (js_all and py.exists()):
        print("[SKIP] 查看器文件缺失（defect_viewer js 源/viewer_serve.py）")
        return 0
    used = set(_RE_JS_FETCH.findall(js_all)) | set(_RE_JS_API_LITERAL.findall(js_all))
    pytext = py.read_text(encoding="utf-8", errors="replace")
    impl = set(_RE_PY_ROUTE.findall(pytext)) | set(_RE_PY_ROUTE_DICT.findall(pytext))
    missing = sorted(used - impl)
    idle = sorted(impl - used)
    print(f"  前端 fetch {len(used)} 个 /api/*，后端实现 {len(impl)} 个")
    if idle:
        print(f"  · 后端未被前端调用：{', '.join(idle)}（只告警）")
    if missing:
        print(f"  × 前端调用但后端无此端点：{', '.join(missing)} → 改 viewer_serve 或删调用")
        return 1
    print("  ✅ 端点集合对齐")
    return 0


def _run_viewer_js_syntax() -> int:
    """查看器 JS 语法闸门：按 **ESM 目标** 校验 app.js 与 js/*.js（147 §五 B12）。

    为什么非要模块目标：`node --check defect_viewer/app.js` 按 CommonJS 解析，**ES module 的
    顶层重复绑定不会报错**——而那一类坏正好是「整站空白、界面无报错」：import 进来的名字与
    本文件顶层同名函数并存时，模块实例化直接中断（2026-12-01 实测：cache.js 导出的 `loadJson`
    撞上 app.js:55 的顶层 `loadJson`，变体页/UV/分件/参考图全空，tab_insights 从 5/5 掉到 0/5）。

    2026-12-07：原来每个文件起一次 `node --check`（35 次进程 ≈1.6s）。改成**一次 node 调用**，
    用 `vm.SourceTextModule` 逐份编译（只编译不执行、不 link，缺模块与顶层 await 都不会误红）。
    判定等价已做负例验证：顶层重复绑定 / 语法错 / 同文件同名函数 三例两种方式都报红，
    缺模块与顶层 await 两种都放行。
    """
    node = shutil.which("node") or shutil.which("node.exe")
    d = HERE / "defect_viewer"
    jdir = d / "js"
    files = [d / "app.js"] + (sorted(jdir.glob("*.js")) if jdir.is_dir() else [])
    files = [p for p in files if p.exists()]
    if not files:
        print("[SKIP] 找不到 defect_viewer JS 源")
        return 0
    if node is None:
        print("[SKIP] 本机无 node，跳过 ESM 语法校验（改动前后请手工按 .mjs 目标 check）")
        return 0

    script = """
import fs from "node:fs";
import vm from "node:vm";
const files = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const out = [];
for (const f of files) {
  try { new vm.SourceTextModule(fs.readFileSync(f, "utf8"), { identifier: f }); out.push([f, null]); }
  catch (e) { out.push([f, (e.name || "Error") + ": " + (e.message || "")]); }
}
console.log(JSON.stringify(out));
"""
    bad = []
    with tempfile.TemporaryDirectory() as td:
        sp = Path(td) / "esm_check.mjs"
        pp = Path(td) / "files.json"
        sp.write_text(script, encoding="utf-8")
        pp.write_text(json.dumps([str(p) for p in files]), encoding="utf-8")
        r = subprocess.run([node, "--experimental-vm-modules", str(sp), str(pp)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        try:
            rows = json.loads((r.stdout or "").strip().splitlines()[-1])
        except (ValueError, IndexError):
            # 老 node 没有 vm.SourceTextModule → 退回逐文件 --check（慢但口径不变）
            rows = []
            for p in files:
                tmp = Path(td) / (p.stem + ".mjs")
                tmp.write_bytes(p.read_bytes())
                rr = subprocess.run([node, "--check", str(tmp)],
                                    capture_output=True, text=True, encoding="utf-8", errors="replace")
                rows.append([str(p), None if rr.returncode == 0 else (rr.stderr or rr.stdout or "")])
        by_file = {Path(f).resolve(): msg for f, msg in rows}
        for p in files:
            msg = by_file.get(p.resolve())
            if msg:
                head = [l for l in str(msg).splitlines() if l.strip()][:3]
                bad.append((p.relative_to(HERE).as_posix(), head))

    for name, head in bad:
        print(f"  × {name} 不是合法 ES 模块：")
        for l in head:
            print(f"      {l[:160]}")
    print(f"  toollint/js-syntax：{len(files)} 个 JS 源 / ESM check 失败 {len(bad)}")
    if bad:
        print("    （顶层同名 = 模块实例化中断，页面全空且无报错；改名或走 import 别名，别只看不跑）")
        return 1
    return 0


def _run_archived_plan() -> int:
    """搬迁账与盘面一致性（R42-F2）：`files.archived` 的每条都该是**已执行**的记录。

    2026-12-03/04 那次结构重排是手工按清单执行的：账与 refs 先写成目标态，文件随后搬。
    搬到两个「独角兽」时中断（选稿池目录没建、第二批没启动），于是 20 条账变成
    「旧位置还在、新位置没有」——refs 指向新位置全 404，而账本自己看起来完全正常：
    75 条 refs 里只有 3 条露出症状，其余 17 条因为没人引用所以静默。
    这类「账预填、盘没跟」只能靠闸门报，否则下次还是等人偶然撞见。

    只报「旧在 · 新缺」这一种：都在 = 复制未清（可容忍）；都缺 = 件真丢，
    另有 DELIVERABLE_MISSING 管，不在这里重复。
    """
    dist = ROOT / "rigcheck-dist"
    if not dist.is_dir():
        print("[SKIP] 无 rigcheck-dist，跳过搬迁账一致性检查")
        return 0
    bases = [ROOT / "rigcheck-assets", dist, ROOT]

    def hit(rel: str) -> bool:
        rel = str(rel).replace("\\", "/")
        for b in bases:
            p = b / rel
            if rel.endswith("/"):
                if p.is_dir():
                    return True
            elif p.is_file():
                return True
        return False

    bad, n, broken = [], 0, []   # broken = 账本自己读不出来（不是「没账」）
    for ap in sorted(dist.glob("*/asset.json")):
        try:
            data = json.loads(ap.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            # 拆前 continue：该资产的搬迁账一条都不核对，闸却打印「未执行 0」= 合格。
            # 与 docs/1035 §五 同一判据：降级后界面变成「没事」，就必须留痕（docs/1037）。
            broken.append((ap.parent.name, f"{type(e).__name__}: {e}"))
            continue
        arch = (data.get("files") or {}).get("archived")
        if not isinstance(arch, dict):
            continue
        for old, new in arch.items():
            n += 1
            if hit(old) and not hit(new):
                bad.append((ap.parent.name, old, new))
    for asset, old, new in bad:
        print(f"  × {asset}：账说已搬走，盘上还在旧位置 —— {old}")
        print(f"      新位置缺：{new}")
    for asset, err in broken:
        print(f"  × {asset}：asset.json 不可读，搬迁账无从核对（{err}）")
    print(f"  toollint/archived-plan：{n} 条账 / 未执行 {len(bad)} / 账本不可读 {len(broken)}")
    if broken:
        return 2   # 有账本读不出来 = 这道闸没资格判「一致」（缺件与有违规同理，2 优先）
    return 1 if bad else 0


def _run_viewer_js_tests() -> int:
    """查看器 JS 单测闸门（R38-F32）：node 直跑 `defect_viewer/js/*.test.mjs`。

    为什么要这道闸：`js/match.test.mjs` 自 2026-12-02 就在仓里（锁 matchAssetDefect 的四条
    复现路径），但**没有任何命令会跑它**——只靠人记得敲的测试和没有测试是同一件事，
    正是 R38 第十七批在打的「假覆盖」（报告在盘≠覆盖在跑）。
    色阶外提（`util.sevHex`）之所以值，前提也是它的单测真进闸：否则「抽出来可测」
    只是把闭包换成一个更没人看的文件。

    单测自报「N 通过 / M 失败」并以退出码收口，这里只按退出码判、把断言数汇总打印。
    本机无 node 时 SKIP 不判红（与 viewer_js_syntax 同口径）。
    """
    node = shutil.which("node") or shutil.which("node.exe")
    jdir = HERE / "defect_viewer" / "js"
    files = sorted(jdir.glob("*.test.mjs")) if jdir.is_dir() else []
    if not files:
        print("[SKIP] defect_viewer/js 下没有 *.test.mjs")
        return 0
    if node is None:
        print("[SKIP] 本机无 node，跳过查看器 JS 单测（手工：node defect_viewer/js/<x>.test.mjs）")
        return 0
    bad, n_pass = [], 0

    def _one(p):
        try:
            r = subprocess.run([node, str(p)], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=120,
                               cwd=str(HERE.parent))
            return (p, r.returncode, (r.stdout or "") + (r.stderr or ""))
        except subprocess.TimeoutExpired:
            return (p, 1, "超时 >120s")

    # 19 个测试件各起一次 node（1.4s 里大半是启动）；并发 4 条，输出按文件名顺序收集
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=4) as ex:
        rows = list(ex.map(_one, files))
    for p, rc, out in rows:
        # 两种收尾口径都认：match.test.mjs 的英文「N pass / M fail」与中文「N 通过 / M 失败」
        m = re.search(r"(\d+)\s*(?:通过|pass)\s*/\s*(\d+)\s*(?:失败|fail)", out)
        if m:
            n_pass += int(m.group(1))
        if rc != 0:
            tail = [l for l in out.splitlines() if l.strip()][-4:]
            bad.append((p.name, tail))
    for name, tail in bad:
        print(f"  × {name} 失败：")
        for l in tail:
            print(f"      {l[:160]}")
    print(f"  toollint/viewer-js-tests：{len(files)} 个测试件 / {n_pass} 项断言 / 失败 {len(bad)}")
    return 1 if bad else 0


def _run_viewer_three_version() -> int:
    """three 版本单源：`defect_viewer/THREE_VERSION` 是 CI 与本机 vendor 的共同锁。

    2026-12-07 前本机 vendor 是 r161、CI 拉 0.187.0：页面在本地绿、CI 在另一版绿，
    两边都可能看不见对方的 API 漂移。现在版本号只写在 THREE_VERSION；CI 读它装包，
    本闸读 vendor 文件头 REVISION 对拍。缺 vendor 是环境未装（同 viewer_contract
    --boot-only 口径，SKIP 不判红），版本不一致才是真红。
    """
    d = HERE / "defect_viewer"
    vf = d / "THREE_VERSION"
    if not vf.exists():
        print("  × 缺 defect_viewer/THREE_VERSION（three 版本无单一来源）")
        return 1
    expected = vf.read_text(encoding="utf-8").strip()
    vendor = d / "vendor"
    rev = None
    for fn in ("three.core.js", "three.module.js"):
        p = vendor / fn
        if not p.exists():
            continue
        head = p.read_text(encoding="utf-8", errors="replace")[:65536]
        m = re.search(r"const REVISION\s*=\s*['\"](\d+)['\"]", head)
        if m:
            rev = m.group(1)
            break
    if rev is None:
        print(f"  [SKIP] vendor/three 未安装（锁 {expected}）；CI 会在前端依赖步装好")
        return 0
    # npm 的 three@0.187.0 → REVISION '187' 是中段，不是末段 0
    want = expected.split(".")[1] if re.fullmatch(r"\d+\.\d+\.\d+", expected) else expected.lstrip("r")
    if rev != want:
        print(f"  × three 版本漂移：THREE_VERSION={expected}（期望 r{want}） vs vendor REVISION=r{rev}")
        return 1
    print(f"  toollint/viewer-three-version：THREE_VERSION={expected} · vendor r{rev} ✓")
    return 0


def _find_tsc() -> list | None:
    """找 tsc：PATH 上的独立安装优先，其次走 npx（本仓无 package.json/node_modules）。"""
    tsc = shutil.which("tsc")
    if tsc:
        return [tsc]
    npx = shutil.which("npx")
    if npx:
        return [npx, "-y", "-p", "typescript@7", "tsc"]
    return None


def _run_viewer_tscheck() -> int:
    """查看器 js/ 类型检查（2026-12-04）：`tsc --checkJs` 只覆盖 `js/**`，app.js 与 vendor 不入范围。

    为什么不查 app.js：实测 2026-12-04，app.js 258KB / 255 条，其中 226 条是
    `dataset`/`checked`/`value` on Element 这类 DOM 类型缺省，17 条是 `let setAsset = () => {}`
    零参占位符；全量开 checkJs 的净效果是让人学会无视红字，与「假绿」是同一种病。
    js/ 那 11 个模块 106KB 只有 3 条，加类型是净收益——而且拆分越往后，新模块自动受检。

    本仓不装 node_modules：仓库里只有 tsconfig.json 与 js/globals.d.ts 两个源文件，
    tsc 由 npx 从本机缓存拉起（首次约 3s，之后秒级）。本机无 tsc/npx 时 SKIP，不判红。
    """
    cfg = HERE / "defect_viewer" / "tsconfig.json"
    if not cfg.exists():
        print("[SKIP] 没有 defect_viewer/tsconfig.json")
        return 0
    cmd = _find_tsc()
    if cmd is None:
        print("[SKIP] 本机无 tsc/npx，跳过 js/ 类型检查")
        print("    （手工跑：npx -y -p typescript@7 tsc -p _rigcheck/defect_viewer/tsconfig.json）")
        return 0
    try:
        r = subprocess.run(cmd + ["-p", str(cfg), "--pretty", "false"],
                           cwd=str(HERE.parent), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=180)
    except subprocess.TimeoutExpired:
        print("[SKIP] tsc 超时 >180s（首次拉包或网络慢），本次不判")
        return 0
    errs = [ln for ln in ((r.stdout or "") + (r.stderr or "")).splitlines() if "error TS" in ln]
    if not errs:
        n = len(list((HERE / "defect_viewer" / "js").glob("*.js")))
        print(f"  toollint/viewer-types：{n} 个 js/ 模块 / tsc --checkJs 0 错")
        return 0
    for ln in errs[:15]:
        print("  × " + ln.replace(str(HERE.parent) + "/", "")[:170])
    if len(errs) > 15:
        print(f"    …… 共 {len(errs)} 条，只列前 15")
    print(f"  toollint/viewer-types：{len(errs)} 条类型错误（改 JSDoc 标注或 js/globals.d.ts）")
    return 1


def _run_viewer_ai_contract() -> int:
    """查看器「AI 操作契约」闸门（152）：defect_viewer/contract.json 是清单的唯一存放处。

    判五件事，缺一即红：
      1. 清单里的静态 testid 在 index.html 中**恰好出现一次**（改名/漏打/重复都红）；
         例外：0 次时允许在 app.js 的 spec 数组里以字面量声明一次（`testid: 'vw-x'`），
         即「生成式静态」——164 起变体页 5 个 tab 由 V_TAB_SPECS 生成 DOM，字面量仍在代码里，
         运行时由 viewer_contract_check 按 static 清单逐个查活 DOM 兜住，契约强度不降；
      2. 清单里的动态 testid 在 app.js 中至少出现一次（生成代码删了就红）；
      3. 清单外的 testid（漂移）判红——契约的意义就是脚本敢照着写，漂了就等于契约失效；
      4. URL 参数双向对齐：清单里的要被读写，app.js 用到的不能是清单外的；
      5. window.__V 运行时 API（js_api 段）：成员在 `window.__V = {...}` 里定义、快照字段在
         snapshot() 里返回、全局量有写入点——运行时脚本靠它读数，改字段名不能只静默变 undefined。
    """
    cpath = HERE / "defect_viewer" / "contract.json"
    html = HERE / "defect_viewer" / "index.html"
    js = HERE / "defect_viewer" / "app.js"
    if not (cpath.exists() and html.exists() and js.exists()):
        print("[SKIP] 查看器契约文件缺失（contract.json / index.html / app.js）")
        return 0
    try:
        c = json.loads(cpath.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"  × contract.json 解析失败：{e}")
        return 1
    html_s = html.read_text(encoding="utf-8", errors="replace")
    # 拆分批次后证据可能在 js/ 子模块（spec 数组/快照/全局量），核对合并源（见 _viewer_js_text）
    js_s = _viewer_js_text()
    static = {k for k in c.get("static", {}) if not k.startswith("_")}
    dynamic = {k for k in c.get("dynamic", {}) if not k.startswith("_")}
    params = {k for k in c.get("url_params", {}) if not k.startswith("_")}
    problems = []

    html_ids = _testids(html_s)
    js_ids = _testids(js_s)
    # 静态 testid 的两条合法出处：写死在 index.html，或由 app.js 的 spec 数组生成（字面量声明一次）。
    # 「DOM 是生成的就当契约失效」是误判——脚本要的是这个 testid 一定在活 DOM 里，
    # 那件事由 viewer_contract_check 按 static 清单逐个查，比数源码字面量更硬。
    gen_static = []
    for tid in sorted(static):
        n = html_ids.count(tid)
        if n == 1:
            continue
        if n == 0:
            m = len(re.findall(r"testid\s*:\s*['\"]" + re.escape(tid) + r"['\"]", js_s))
            if m == 1:
                gen_static.append(tid)
                continue
            if m > 1:
                problems.append(f"静态 testid {tid} 在 app.js 的 spec 里声明了 {m} 次（应恰好 1 次）")
                continue
        problems.append(f"静态 testid {tid} 在 index.html 出现 {n} 次、app.js spec 声明 0 次"
                        f"（应恰好一处声明）")
    for tid in sorted(dynamic):
        if tid in js_ids:
            continue
        # 生成器把 testid 当参数传入时（outfit_scope.scopeNote(..., 'vw-x') 的模板里写的是
        # data-testid="${testid}"），具体字面量只出现在调用点、不在 data-testid= 位置——
        # 旧判据只认后者，把「有生成点」误判成「生成代码被删了」（doctor/viewer_ai_contract 的 4 条）。
        # 与「生成式静态」同口径：字面量恰好 1 处 = 有生成点；0 处 = 生成代码被删；>1 = 重复定义。
        n = len(re.findall(r"['\"]" + re.escape(tid) + r"['\"]", js_s))
        if n == 1:
            continue
        if n > 1:
            problems.append(f"动态 testid {tid} 在 js 里出现 {n} 次字面量（应恰好 1 处调用点）")
        else:
            problems.append(f"动态 testid {tid} 在 app.js 里没有生成点（生成代码被删了？）")
    for tid in sorted(set(html_ids) | set(js_ids)):
        if "${" in tid:
            continue   # 模板占位符（data-testid="${s.testid}"）：具体值由 spec 数组字面量逐个登记
        if tid not in static and tid not in dynamic:
            problems.append(f"testid {tid} 未登记进 contract.json（清单漂移）")
    used_params = set(_RE_URLPARAM.findall(js_s))
    for p in sorted(params - used_params):
        problems.append(f"URL 参数 {p} 登记在清单里但 app.js 没读写")
    for p in sorted(used_params - params):
        problems.append(f"URL 参数 {p} 被 app.js 使用但没登记进 contract.json")

    # 5) window.__V 运行时 API（160）：成员/快照字段/全局量三面静态核对
    js_api = c.get("js_api", {})
    members = {k for k in js_api.get("members", {}) if not k.startswith("_")}
    globals_ = {k for k in js_api.get("globals", {}) if not k.startswith("_")}
    snap_fields = {k for k in js_api.get("snapshot_fields", {}) if not k.startswith("_")}
    m_v = re.search(r"window\.__V\s*=\s*\{(.*?)\n\};", js_s, re.S)
    # 成员两种写法都认：`key: ...` 与 ES6 简写 `key,`
    v_members = set(re.findall(r"(?m)^  ([A-Za-z_$][\w$]*)\s*(?::|,)", m_v.group(1))) if m_v else set()
    for mem in sorted(members - v_members):
        problems.append(f"js_api 成员 {mem} 登记在清单里但 window.__V 里没定义")
    for mem in sorted(v_members - members):
        problems.append(f"window.__V.{mem} 未登记进 contract.json 的 js_api 段（清单漂移）")
    for g in sorted(globals_):
        if not re.search(rf"window\.{g}\b", js_s):
            problems.append(f"js_api 全局量 window.{g} 在 app.js 里没有写入点")
    m_snap = re.search(r"function snapshot\(\)\s*\{(.*?)\n\}", js_s, re.S)
    snap_body = m_snap.group(1) if m_snap else ""
    snap_keys = set(re.findall(r"(?m)^    ([A-Za-z_$][\w$]*)\s*:", snap_body))
    for f in sorted(snap_fields - snap_keys):
        problems.append(f"快照字段 {f} 登记在清单里但 snapshot() 没返回")
    for f in sorted(snap_keys - snap_fields):
        problems.append(f"snapshot() 返回字段 {f} 未登记进 contract.json（清单漂移）")

    gen_note = f"（其中 {len(gen_static)} 个由 app.js spec 生成：{', '.join(gen_static)}）" if gen_static else ""
    print(f"  契约清单：静态 {len(static)} · 动态 {len(dynamic)} · URL 参数 {len(params)}"
          f" · __V 成员 {len(members)} · 快照字段 {len(snap_fields)}")
    if gen_note:
        print(f"  · 生成式静态 testid{gen_note}")
    if problems:
        for p in problems:
            print(f"  × {p}")
        return 1
    print("  ✅ testid 集合、URL 参数与 window.__V API 都对齐清单")
    return 0


def _run_viewer_a11y_contract() -> int:
    """查看器无障碍契约闸门（154）：contract.json 的 a11y 段是清单的唯一存放处。

    判四件事：
      1. required_attrs：清单要求的 ARIA 属性在 index.html 的对应元素上**确实存在**（值也要对）；
      2. js_attrs：运行期才设的属性（aria-expanded 等）在 app.js 里**有写入点**；
      3. css_features：:focus-visible / prefers-reduced-motion / skip-link / visually-hidden
         这些底座在 index.html 内联样式或 viewer.css（拆分第三批外提）里**不能被删**；
      4. keyboard：声明支持的键名在 app.js 里**有处理**；
      5. js_patterns：行为类无障碍（形状冗余的接缝分支、option 角色、inert 同步）
         在 app.js 里**有对应代码**。

    只查静态面——真浏览器里的行为（焦点是否真的交还、Tab 是否真的被圈住）由
    viewer_a11y_check.py 验，两者互补。
    """
    cpath = HERE / "defect_viewer" / "contract.json"
    html = HERE / "defect_viewer" / "index.html"
    js = HERE / "defect_viewer" / "app.js"
    css = HERE / "defect_viewer" / "viewer.css"
    if not (cpath.exists() and html.exists() and js.exists()):
        print("[SKIP] 查看器无障碍契约文件缺失（contract.json / index.html / app.js）")
        return 0
    try:
        c = json.loads(cpath.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"  × contract.json 解析失败：{e}")
        return 1
    a11y = c.get("a11y", {})
    html_s = html.read_text(encoding="utf-8", errors="replace")
    # 拆分批次后键盘处理/行为片段可能随页面域进 js/ 子模块，核对合并源（见 _viewer_js_text）
    js_s = _viewer_js_text()
    # 拆分第三批（2026-11-30）：<style> 外提 viewer.css 后，CSS 底座可能在这份样式文件里
    # （index.html 若回体内联样式仍在 html_s，两边并查，不漏判）。
    css_s = css.read_text(encoding="utf-8", errors="replace") if css.exists() else ""
    problems = []

    # 取 index.html 里每个 data-testid 元素所在的整段标签（属性都在标签里）
    tags = {}
    for m in re.finditer(r"<[a-zA-Z][^>]*?data-testid=[\"']([^\"']+)[\"'][^>]*>", html_s):
        tags.setdefault(m.group(1), m.group(0))

    for tid, attrs in (a11y.get("required_attrs") or {}).items():
        tag = tags.get(tid)
        if not tag:
            problems.append(f"required_attrs：index.html 里找不到 data-testid={tid}")
            continue
        for a in attrs:
            name = a.split("=")[0]
            if (" " + name + "=") not in tag:
                problems.append(f"{tid} 缺属性 {name}")
            elif "=" in a:
                want = a.split("=", 1)[1]
                if (name + "=\"" + want + "\"") not in tag:
                    problems.append(f"{tid} 的 {name} 应为 {want}（实际 {tag}）")
    for tid, attrs in (a11y.get("js_attrs") or {}).items():
        for a in attrs:
            if f"setAttribute('{a}'" not in js_s and f'setAttribute("{a}"' not in js_s:
                problems.append(f"js_attrs：app.js 里没有 {a} 的写入点（{tid}）")
    for feat in a11y.get("css_features") or []:
        if feat not in html_s and feat not in css_s:
            problems.append(f"css_features：index.html / viewer.css 里找不到 {feat}")
    for key in a11y.get("keyboard") or []:
        if f"'{key}'" not in js_s and f'"{key}"' not in js_s:
            problems.append(f"keyboard：app.js 里没有 {key} 的处理")
    for tid, pats in (a11y.get("js_patterns") or {}).items():
        if tid.startswith("_"):
            continue
        for pat in pats:
            if pat not in js_s:
                problems.append(f"js_patterns：app.js 里没有 {pat}（{tid}）")

    n_attr = sum(len(v) for v in (a11y.get("required_attrs") or {}).values())
    n_pat = sum(len(v) for k, v in (a11y.get("js_patterns") or {}).items() if not k.startswith("_"))
    print(f"  无障碍契约：静态属性 {n_attr} 条 · 运行期属性 {len(a11y.get('js_attrs') or {})} 类 · "
          f"CSS 底座 {len(a11y.get('css_features') or [])} · 键盘 {len(a11y.get('keyboard') or [])} 键 · "
          f"代码片段 {n_pat}")
    if problems:
        for p in problems:
            print(f"  × {p}")
        return 1
    print("  ✅ ARIA 属性 / CSS 底座 / 键盘处理都对齐清单")
    return 0


def _run_deliver_contract() -> int:
    """deliver 出库链三向映射一致性（R15-F2/F9）：DELIVER_CHAIN 的 probe 必须在 TOOLS 台账、
    report 后缀不得撞名、manifest_flag 必须确实是 manifest.py 的 argparse 参数。
    这三处原来是字符串契约、无机器检查（探针改字段名 → manifest 静默丢块）；现在同表定义 + 这里兜底。"""
    problems = []
    roles = [c["role"] for c in DELIVER_CHAIN]
    if len(roles) != len(set(roles)):
        problems.append(f"role 撞名：{roles}")
    reports = [c["report"] for c in DELIVER_CHAIN]
    if len(reports) != len(set(reports)):
        problems.append(f"report 后缀撞名：{reports}")
    for c in DELIVER_CHAIN:
        if c["probe"] not in TOOLS:
            problems.append(f"{c['role']}: probe {c['probe']!r} 不在 TOOLS 台账")
    man = HERE / _script("manifest")
    mtxt = man.read_text(encoding="utf-8", errors="replace") if man.is_file() else ""
    for c in DELIVER_CHAIN:
        if f'add_argument("{c["manifest_flag"]}"' not in mtxt:
            problems.append(f"{c['role']}: manifest.py 无参数 {c['manifest_flag']}")
    desc = " / ".join(f"{c['role']}:{c['probe']}→*_{c['report']}.json({c['manifest_flag']})"
                      for c in DELIVER_CHAIN)
    if problems:
        print(f"  × deliver 三向映射不一致 {len(problems)} 处：")
        for p in problems:
            print("   - " + p)
        return 1
    print(f"  deliver 链 {len(DELIVER_CHAIN)} 环一致：{desc}")
    return 0


# ── 公开 clone 形态（doctor --public）────────────────────────────────────────
# 公开仓只收 md + asset.json（根 .gitignore 白名单），模型二进制与 .work 不在库，
# 读数落独立账仓 rigcheck-data。于是 status/docslint/table/critique 在公开 clone 上
# **必然红**，且与真回归混在同一张脸上——doctor 作为「提交前闸门」在公开侧等于没有信号。
# 处置：只把「已经知道是缺件导致的」条目按名字 + 行内正则降级为预期缺件并单列计数；
# **没登记的 red 一律照红**。判据放宽到「已知缺件」，不放宽到「所有红」。
# 缺件原因的实测与边界见 docs/143；入口声明见根 README「公开 clone 的预期红项」。
PUBLIC_EXPECTED = {
    "status": (r"(?:DELIVERABLE|GEN_SRC|VRM)_MISSING:",
               "交付/生成件不在公开库"),
    "docslint": (r"目录表声明了盘上不存在的文件|证据指针 `_rigcheck/reports/.*` 不存在",
                 "说明.md 目录表/证据指针指向未入库的 .blend/.glb 与料（docs/219 账/料分治）"),
    "table": (r"(?:fact 占位符|生成块) .* 已过期",
              "二进制派生事实（三角面/段数）无法在无件 clone 上现算"),
    "critique": (r"证据路径不存在",
                 "台账证据指向被 .gitignore 的料（png/dump）"),
}
# `真源塌缩` 故意不登记：它意味着账仓（rigcheck-data）没 clone 到位，属于装错不是缺件，
# 必须继续红，否则「少 clone 一个仓库」会被 --public 顺手盖掉。

_RED_LINE = re.compile(r"^\s*(?:×|\[红\])")


def classify_public(name: str, text: str) -> tuple[list[str], int]:
    """把一次体检的 stdout 按 PUBLIC_EXPECTED 分拣：返回 (仍需算红的行, 降级条数)。

    只动「以 × 或 [红] 开头的条目行」，其余输出原样保留（表头、明细、建议不动）。
    降级行前缀换成 ·，并标注原因与 `[public]`，让读者一眼看出「这行是被豁免的，不是通过的」。
    """
    rule = PUBLIC_EXPECTED.get(name)
    out, expected = [], 0
    for ln in text.splitlines():
        if rule and _RED_LINE.match(ln) and re.search(rule[0], ln):
            expected += 1
            out.append(_RED_LINE.sub(lambda m: m.group(0).replace("×", "·").replace("[红]", "·"), ln, count=1)
                       + f"   ← [public] 预期缺件：{rule[1]}")
            continue
        out.append(ln)
    return out, expected


def _run_check(name: str, fn) -> int:
    """跑单项体检并兜异常（147 B6：单体检崩不得让整条 doctor 断，汇总必须在）。"""
    try:
        rc = fn()
        # 保留 2：拒绝执行（输入不可信）与「有违规」在单项层要分得开（docs/1037）；
        # doctor 的汇总仍只判「通过与不通过」，2 落到 failed 里照红。
        return 0 if rc == 0 else (2 if rc == 2 else 1)
    except SystemExit as e:  # 子命令用 SystemExit 报错
        # 退 1 会把「体检自己崩了」记成「有违规」——人去改的正是被检查的东西（docs/1037 的同一条线）。
        print(f"× 体检拒判（rc=2 —— 不是「有违规」）：{e}")
        return 2
    except Exception as e:
        # 同上：体检自己抛异常是「没判」，不是「不合格」。doctor 汇总仍照红（2 落 failed）。
        print(f"× {name} 体检拒判（rc=2 —— 不是「有违规」）：{type(e).__name__}: {e}")
        return 2


# ── `run.py check`：13 个「能落盘读数」的检查脚本的统一入口 ────────────────────
# 12-05 之前这批脚本各自只能手敲：它们都收了 `--json <path>`，但没有人调用，
# 读数落在哪、用哪一版，全看当时那个人记得什么。这里给它们一张**名字表**：
# 名字 → 脚本 + 是否需要 serve + 会不会改盘。`--json` 的落点是固定的
# `reports/checks/<名字>.json`，因此下游（账本、文档、回归）可以按名字引用。
CHECKS = {
    # 名字: (脚本, 是否需要先起 serve, 会不会改盘)
    "e1-gate":            ("e1_gate.py", False, False),
    "head-split":         ("head_split_scan.py", False, False),
    "redraw-candidates":  ("redraw_candidates.py", False, False),
    "e1-synthetic":       ("e1_synthetic_test.py", False, False),
    "arp-patch":          ("arp_headless_patch.py", False, True),
    "normalize-paths":    ("normalize_asset_paths.py", False, True),
    "parts-tab":          ("parts_tab_check.py", True, False),
    "dimension":          ("dimension_check.py", True, False),
    "vtabs-config":       ("vtabs_config_check.py", True, False),
    "render-registry":    ("render_registry_check.py", True, False),
    "tab-insights":       ("tab_insights_check.py", True, False),
    "variant-selection":  ("variant_selection_check.py", True, False),
    "variant-redesign":   ("variant_redesign_check.py", True, False),
    "status-schema":      ("status_schema.py", False, False),
}


def cmd_check(a) -> int:
    """跑一个「能落盘读数」的检查脚本，读数固定落 `reports/checks/<名字>.json`。

    为什么需要这层：这批脚本 12-05 之前是「能落盘但没人调」——`--json` 写在每个脚本里，
    可读数落在哪、用的哪一版，全凭当时那个人记得什么。名字表把三件事固定下来：
    **谁在跑**（脚本与名字一一对应）、**落到哪**（固定路径，可按名引用）、
    **会不会改盘**（改盘的必须显式 `--allow-write`）。

    serve 类的 7 个要先有控制台在跑：这里不替你起（起 serve 是长驻进程，
    混进一条检查命令里会让人以为命令退出了、其实端口还占着），只在 `--print-cmd` 里点明。
    """
    import subprocess
    if a.list:
        print(f"{'名字':20s} {'需要 serve':10s} {'会改盘':6s} 脚本")
        for name, (script, need_serve, mutates) in CHECKS.items():
            print(f"{name:20s} {'是' if need_serve else '否':10s} {'是' if mutates else '否':6s} {script}")
        return 0
    if not a.name:
        print("× 需要检查名，或用 --list 看全部")
        return 2
    if a.name not in CHECKS:
        print(f"× 未知检查：{a.name}（--list 看全部）")
        return 2
    script, need_serve, mutates = CHECKS[a.name]
    if mutates and not a.allow_write:
        print(f"× `{a.name}` 会改盘（{script}），确认要跑请加 --allow-write")
        return 2
    out = Path(a.json_out) if a.json_out else (REPORTS / "checks" / f"{a.name}.json")
    cmd = [sys.executable, str(HERE / script)] + list(a.args or []) + ["--json", str(out)]
    if a.print_cmd:
        print(" ".join(cmd))
        if need_serve:
            print("# 该检查走浏览器：先另开一个终端跑 `python _rigcheck/viewer_serve.py`（默认端口）")
        return 0
    out.parent.mkdir(parents=True, exist_ok=True)
    print(f"→ {' '.join(cmd)}", flush=True)
    r = subprocess.run(cmd, cwd=str(HERE.parent))
    if r.returncode == 0:
        print(f"√ {a.name}：读数 {out}" if out.exists() else f"⚠ {a.name} rc=0 但没有落读数：{out}")
    return r.returncode


def _run_status_schema() -> int:
    """校验 status 文档的字段契约（docs/773 P0、docs/778）。

    数据源优先级（2026-12-09, D8）：**同一进程里 status 刚现算的 doc** > 盘上
    `reports/status.json`。原先只读盘上文件，而 doctor 的 status 只算不落盘——于是
    「schema 校验」其实在查一本没人刷新的旧账：本机重写后转绿，换台机器照样红，
    红绿取决于上次谁跑过 `status --write`，不取决于代码。盘上文件只在没有现算 doc
    （单跑 `status_schema` 子命令、或 status 提前 rc=2 退出）时兜底。
    """
    global _LAST_STATUS_DOC
    import status_schema
    doc, src = _LAST_STATUS_DOC, "现算"
    if doc is None:
        path = os.path.join(HERE, "reports", "status.json")
        if not os.path.exists(path):
            print("  [SKIP] 账仓未见 status.json（未 clone 或还没跑过 run.py status）")
            return 0
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        src = "盘上快照（未现算）"
    errs = status_schema.validate(doc)
    n = len(doc.get("assets") or [])
    if errs:
        print(f"  × status schema 违规 {len(errs)} 处（{n} 件资产，源={src}）：")
        for e in errs[:20]:
            print("     " + e)
        if len(errs) > 20:
            print(f"     … 还有 {len(errs) - 20} 处；全量看 python _rigcheck/status_schema.py")
        return 1
    print(f"  ✅ status schema 通过：{n} 件资产 × {len(status_schema.ASSET)} 个键（源={src}）")
    if src != "现算":
        print("     ⚠ 校验的是盘上快照；要查当前代码产出的形状，先跑 run.py doctor 或 status --write")
    return 0


def cmd_doctor(a) -> int:
    """（缓存壳）默认只读模式走判词缓存；--write/--tests/--public 各自变体直跑。"""
    if getattr(a, "write", False) or getattr(a, "tests", False) or getattr(a, "public", False):
        return _doctor_body(a)
    return _gate("doctor", a, lambda: _doctor_body(a))


def _doctor_body(a) -> int:
    """doctor 壳：体检内部用目录快照，退出时还原——缓存键要按干净盘面算。"""
    try:
        return _doctor_body_impl(a)
    finally:
        # 装过才卸：用 sys.modules 查，不靠 except 兜（R43-F5 只罚增量，别自己造一处）
        m = sys.modules.get("fsmemo")
        if m is not None:
            m.uninstall()


def _doctor_body_impl(a) -> int:
    """一条命令串跑全部秒级体检：status + layout + docslint + table + toollint + critique + viewer（契约/JS 语法/类型/a11y）+ flowcheck + backup_manifest。
    **默认只读**（R44-F1，2026-12-05）：status 只算不落盘、backup 走 `--dry-run`；
    原先两处会写 `status.json` 与 `backup_manifest.sha256`，于是每台机器体一次检就各写
    一本账，树自己长出两处未提交改动，且首跑还红一次（清单刚被它改写）。
    要刷新这两本账，显式加 `--write`。
    收编原孤儿工具（flowcheck/docs_lint/backup_manifest 不再各自为战）；提交前跑一次。
    `--tests` 追加 selftest（R31-F3：test_*.py 有了执行入口）——它约 +26s，默认不串，免得「秒级」口径失真。
    `--public` 公开 clone 形态：二进制与账仓不在盘导致的四项结构性红降级为「预期缺件」（PUBLIC_EXPECTED），
    显式登记以外的 red 照红；工作树体检仍跑默认模式，两者不互相代替。
    backup 在只读模式下逐件差集**只作信息**（清单属于「算它的那台机器」）：`[丢件]` 不判红，
    只在 `--write` 里当真（要覆盖清单，丢件必须先看见）。"""
    try:
        import fsmemo
    except ImportError:
        fsmemo = None      # 快照是可选的提速层：缺件就跑原速
    if fsmemo is not None and not os.environ.get("RIGCHECK_NO_FSMEMO"):
        # RIGCHECK_NO_FSMEMO=1 = 对照实验：关掉快照看判词有没有差
        fsmemo.install()

    # R8-F5：不再给 Namespace 打补丁（a.json=...），改为调用处显式传参；
    # argparse 路径（run.py status --json x）仍由 _UNSET 哨兵读 a.json。
    write = bool(getattr(a, "write", False))
    checks = [
        ("status", lambda: cmd_status(a, json_out=None, write=write)),
        ("status_schema", _run_status_schema),
        ("layout", lambda: cmd_layout(a, json_out=None)),
        ("table", lambda: cmd_table(a)),          # 生成者先跑：docslint 读的就是它写的索引与计数
        ("docslint", lambda: cmd_docslint(a)),
        ("archived_plan", _run_archived_plan),
        ("toollint", lambda: cmd_toollint(a)),
        ("critique", lambda: cmd_critique(a)),
        ("viewer", _run_viewer_contract),
        ("viewer_js_syntax", _run_viewer_js_syntax),
        ("viewer_js_tests", _run_viewer_js_tests),
        ("viewer_three_version", _run_viewer_three_version),
        ("viewer_types", _run_viewer_tscheck),
        ("viewer_ai_contract", _run_viewer_ai_contract),
        ("viewer_a11y_contract", _run_viewer_a11y_contract),
        ("deliver_contract", _run_deliver_contract),
        ("flowcheck", lambda: _run_flowcheck(a.asset)),
        ("backup_manifest", lambda: _run_backup(dry=not write)),
    ]
    if getattr(a, "tests", False):
        checks.append(("selftest", lambda: cmd_selftest(
            argparse.Namespace(only="", verbose=a.verbose))))
    failed = []
    public = bool(getattr(a, "public", False))
    excused = 0
    # 同进程扫描复用（2026-12-07）：status 与 table 各全树扫一遍（各 7s），同一进程同一份盘
    # ⇒ 第二次纯重复。doctor 默认只读（--write 只写文档/清单，不动资产盘），故整段开缓存。
    status_scan.set_scan_memo(True)
    try:
        for name, fn in checks:
            print(f"\n── doctor/{name} " + "─" * 40)
            t0 = time.time()
            rc, text = 0, ""
            if public:
                # --public：先收 stdout，再按条目分拣。缺件降级、未登记的红照红。
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = _run_check(name, fn)
                lines, excused_here = classify_public(name, buf.getvalue())
                excused += excused_here
                text = "\n".join(lines)
            else:
                rc = _run_check(name, fn)
            if public:
                print(text)
                if any(_RED_LINE.match(ln) for ln in text.splitlines()):
                    failed.append(name)
                elif rc != 0 and not excused_here:
                    failed.append(name)   # 有非零退出但没打印红条（崩溃/静默失败）仍算失败
            elif rc != 0:
                failed.append(name)
            print(f"  ⏱ {name}：{time.time() - t0:.1f}s")
    finally:
        status_scan.set_scan_memo(False)
    print("\n" + "═" * 60)
    if failed:
        suffix = f"（--public 已豁免 {excused} 项预期缺件）" if public else ""
        print(f"doctor ❌ 未通过{suffix}：{', '.join(failed)}")
        return 1
    if public:
        print(f"doctor ✅ 通过（--public：{excused} 项预期缺件已豁免，未登记的 red 一律照红）")
        print("  · 这是「公开 clone 形态」的判据，不代替工作树体检：有二进制的机器请跑不带 --public 的 doctor")
        return 0
    print("doctor ✅ 全部通过")
    if not write:
        print("  · 只读体检：status.json / backup_manifest.sha256 未写盘（这两本账要刷新加 --write）")
    if not getattr(a, "tests", False):
        print("  · 测试件没在串里（默认只保「秒级」口径）：run.py selftest 或 doctor --tests")
    return 0


def _run_flowcheck(asset=None, extra_args=None) -> int:
    """flowcheck 是**单资产**体检：它取「目录内第一个 OBJ / 绑定成品里的 GLB」，
    拿全树当 target 会把 A 的 OBJ 和 B 的 GLB 串在一起判，结果没有意义。

    原先这里写 `flowcheck.main()`：argparse 缺 target 当场报错，且 main() 从不返回退出码，
    于是 doctor 永远 ❌（假红灯——和 layout 那 1327 条同一种病，2026-11-29）。
    现在：有 `--asset` 就查那一个；没有就显式 SKIP，既不记失败、也不伪装通过。
    **R41-F2 试过默认逐资产**：实测 0/10 全绿——flowcheck 的取件策略会抓到生成源里的
    拆分态 OBJ（UV 缝逐面拆点），S0/S1 连通块与 S3 岛数都按**原始索引**数（丛雨 50,956 块，
    焊后口径不是这个数），假红压过真信号。接线前要先修 flowcheck 的焊后口径与选件策略，
    不能把假红塞进提交闸门。
    **R41-F6 前提已修（2026-12-04，R41 复核轮）**：flowcheck 的 S0/S1 切 0.1mm 焊后口径、
    S3 判据对象按 files.glb 指针定（有指针判 GLB 贴图、OBJ 源只出信息行）、UV token
    `v//vn` 不再算有 UV、覆盖>0 而岛=0 判自洽 FAIL（test_flowcheck_target 18 项钉）。
    8 资产实测假红已消：5 件全绿；剩 3 红都是真信号（小春 0 权重待拍板、两独角兽
    交付件缺失）。doctor 默认仍 SKIP——两独角兽的指针缺失已由 status 报
    DELIVERABLE_MISSING，接进 doctor 会与 status 同因双报；接法留待拍板，别重复试。"""
    target = asset
    if not target or not Path(target).exists():
        print("[SKIP] flowcheck 需要单资产 target（取件策略还会抓 .work/生成源里的废弃件）")
        print("       └ 指定后才会查：run.py doctor . --asset <资产目录名>")
        return 0
    import flowcheck
    return flowcheck.main([str(target)] + list(extra_args or []))


def cmd_flowcheck(a) -> int:
    """R21-F5：flowcheck 此前是孤儿命令（脚本在、doctor 进程内调用，但 run.py 子命令表没有，
    按文档跑 `run.py flowcheck .` 直接 invalid choice）。顶层入口复用同一实现；
    显式指错路径应报错而不是静默 SKIP（SKIP 只属于 doctor 未给 --asset 的场合）。
    R46-F22：`--json` 此前只在 flowcheck.py 自身支持、run.py 入口被截断（机读通道接不进闸门），
    现在透传——落盘路径仍归 flowcheck 解析，本函数只转发参数。"""
    if not Path(a.asset).exists():
        _die(f"找不到资产目录：{a.asset}")
    extra = ["--json", a.json_out] if getattr(a, "json_out", None) else []
    return _run_flowcheck(a.asset, extra_args=extra)


def _run_backup(dry: bool = False) -> int:
    # R10-F2：backup_manifest 是「导入即执行」的模块级脚本，之前的 hasattr(...,'main')
    # 分支恒 False、真正执行靠 import 副作用。现在它提供 main() + __main__ 守卫，
    # 这里用 subprocess 跑成独立进程，别再靠导入副作用。
    # R44-F1：doctor 默认 dry（只读）——重算会按本机盘面重写清单，等于体检自己改账。
    # 2026-12-07：原先进程跑，doctor 的目录快照够不着它（每次全树 4.6s + 5.34GB 哈希）。
    # 现在本模块已有 main() + __main__ 守卫，进程内调用即可；异常时退回子进程，行为不变。
    argv = [sys.executable, str(HERE / _script("backup_manifest"))] + (["--dry-run"] if dry else [])
    try:
        for m in ("backup_manifest",):
            sys.modules.pop(m, None)          # 确保拿到本次工作树里的实现
        import backup_manifest as _bm
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc_in = _bm.main(["--dry-run"] if dry else [])
        lines = buf.getvalue().strip().splitlines()
        p_rc, p_stderr = rc_in, ""
    except Exception:
        p = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace")
        lines = (p.stdout or "").strip().splitlines()
        p_rc, p_stderr = p.returncode, (p.stderr or "")
    if dry:
        # R44-F2：只读体检里逐件差集**只作信息**。清单是「哪台机器算的」的快照，
        # 旧清单里的不入库字节（`.work/`、`绑定过程石山/`、dist 的派生物 glb、
        # `_animlib/src/`）在别的机器上本来就没有——按件判红就是假红（R41-F2 同族）。
        # 谁写谁负责：要按本机盘面重算、让丢件拦下，走 `doctor --write`（那边 rc 照真判）。
        delta = next((ln.strip() for ln in lines if ln.startswith("delta =")), "")
        zones = [ln.strip() for ln in lines if "[缺区]" in ln]
        lost = [ln.strip() for ln in lines if "[丢件]" in ln]
        if delta:
            print("  " + delta)
        for ln in zones:
            print("  " + ln)
        for ln in lost[:3]:
            print("  " + ln)
        if lost:
            print(f"  · 只读：旧清单另有 {len(lost)} 条指纹本机找不到（跨机/跨时刻清单的正常形态，"
                  "不判红；要按本机重算并让丢件拦下，加 --write）")
        print("  --dry-run：未写盘")
        return 0
    # R11-F5：count/total 在 stdout 头部，别只取末 2 行（会被 koharu 明细挤掉）
    keep = [ln for ln in lines if "count =" in ln or "total =" in ln]
    for ln in (keep or lines[-2:]):
        print("  " + ln)
    if p_rc != 0:
        tail = [ln for ln in lines if "[丢件]" in ln][:8] + (p_stderr or "").strip().splitlines()[-2:]
        for ln in tail:
            print("  " + ln.strip())
    return 0 if p_rc == 0 else 1


def cmd_genintake(a) -> int:
    """生成批登记一次过（docs/705）：解包改名 → 逐件体检 → 两两Δ → 刷 status/变体页 → 出表。判据零新增，全走既有函数。"""
    import genintake
    return genintake.run(a)


def hand_block_state(report, mode="warn", expect=5):
    """hand_accept 报告的阻断判定（纯函数，供单测）。

    语义与 hand_accept 一致：WARN/SKIP 不阻断，只有 FAIL 阻断，且仅在 mode="fail" 时才拦。
    返回 (state, why)：state ∈ PASS / PASS-WARN / FAIL / SKIP_OR_BROKEN。
    """
    if not report:
        return ("SKIP_OR_BROKEN", "没读到 hand_accept 报告")
    v = str(report.get("verdict") or "")
    if v not in ("PASS", "PASS-WARN", "FAIL"):
        return ("SKIP_OR_BROKEN", "判词缺失：%r" % v)
    reds = [r["row"] for side in (report.get("sides") or {}).values()
            for r in side.get("rows", []) if r.get("state") == "FAIL"]
    if v == "FAIL":
        return ("FAIL", "红格：%s" % ",".join(sorted(set(reds)) or ["-"]))
    if v == "PASS-WARN":
        warns = [r["row"] for side in (report.get("sides") or {}).values()
                 for r in side.get("rows", []) if r.get("state") == "WARN"]
        return ("PASS-WARN", "告警：%s（不阻断）" % ",".join(sorted(set(warns)) or ["-"]))
    return ("PASS", "五栏全过")


def cmd_hand(a) -> int:
    """手部验收一条命令（hand_accept 的 CLI 壳）：指数量/蹼比/跨链串/覆盖/动作档。"""
    out = Path(a.out) if a.out else REPORTS / "legacy" / "hand.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        out.unlink()                     # 与 gate 同款护栏：崩溃不得复用上一轮读数
    except FileNotFoundError:
        pass
    p = run_blender("hand_accept.py", ["--side", str(a.side), "--expect", str(a.expect),
                                    "--curl", str(a.curl), "--json", str(out)],
                    blend=a.blend, verbose=a.verbose)
    if _crash("手部验收", p, out):
        return 2
    rep = json.loads(out.read_text(encoding="utf-8"))
    state, why = hand_block_state(rep, getattr(a, "hand_mode", "warn"), a.expect)
    print(f"  手部验收 {state}：{why} → {out.name}")
    if getattr(a, "hand_mode", "warn") == "fail" and state in ("FAIL", "SKIP_OR_BROKEN"):
        return 1
    return 0


WEIGHT_PURITY = {
    # 对侧权重质量上限：与修复口径 CROSS_MIN 同源（参照件实测 0.0002，硬零可行）
    "cross_mass": 0.005,
    # 同侧非本肢（骨盆/躯干）质量上限：参照件髋侧有 22% 的 下半身，硬零不可达，
    # 由全库分布标定（.work/wforeign_gate/sweep2.log）
    # 同侧他肢（手区里的 thigh、足区里的 upper_arm）：这个桶是真实缺陷，硬拦
    "limb_mass": 0.02,
    # 躯干/根骨扩散（下半身、spine）：MMD 参照自身 0.792，硬拦会把干净参照判脏，只报
    "torso_mass_warn": 0.30,
    # 本链权重中位下限：残差为零但本链没赋权 = 「假死」（koharu 手部），不是干净
    "chain_med_min": 0.80,
    # 局部死区：中位看不见少数顶点掉权重（fixture 15/119 dead 实测 PASS），用 p05 + 低质占比兜
    "chain_p05_min": 0.50,
    "chain_low_share_max": 0.02,
    "min_verts": 30,
}


def weight_purity_state(rep, cross_mass=None, limb_mass=None, chain_med_min=None):
    """wforeign 判词：返回 (state, why, rows)。

    判定分两轴，因为「外来权重」不是一个东西（ADR §二十.104）：
      · 对侧（cross）—— 真串权，参照件实测 0.0002，硬零可行，且这正是修复口径能清的那类；
      · 同侧非本肢（other：骨盆/躯干）—— 参照件自身就有 22% 的 下半身 混在髋侧顶点上，
        硬零不可达；改为按全库分布标定的质量上限。
    旧口径的「D_foreign p99 == 0mm」被数据否掉：mm = 外来质量 × 探针位移，参照件
    5% 的下半身权重在 620mm 探针下就量出 34mm，把干净的参照判成脏（同 §二十.103 的
    2×/4× 教训：判据必须与探针幅度无关，质量分数才是内禀量）。
    """
    cm = WEIGHT_PURITY["cross_mass"] if cross_mass is None else cross_mass
    lm = WEIGHT_PURITY["limb_mass"] if limb_mass is None else limb_mass
    c = WEIGHT_PURITY["chain_med_min"] if chain_med_min is None else chain_med_min
    rows, bad, skip, warn = [], [], [], []
    for sd in ("L", "R"):
        m = (rep.get("sides") or {}).get(sd) or {}
        if "error" in m or int(m.get("n") or 0) < WEIGHT_PURITY["min_verts"]:
            box_med = m.get("box_chain_med")
            if box_med is not None and int(m.get("n_box") or 0) >= WEIGHT_PURITY["min_verts"] \
                    and float(box_med) < c:
                # 有几何、没权重 = 假死（koharu 型），是 FAIL 不是采样失败
                bad.append("%s 盒内%d顶点本链权重中位 %.2f < %.2f（假死）"
                           % (sd, int(m["n_box"]), float(box_med), c))
            else:
                skip.append("%s:%s" % (sd, m.get("error") or "n=%s" % m.get("n")))
            continue
        cross, limb, torso, cmed = (float(m["cross_max"]), float(m["limb_max"]),
                                    float(m.get("torso_max") or 0.0), float(m["chain_med"]))
        cloth = float(m.get("cloth_max") or 0.0)
        state = "PASS"
        if cross > cm:
            state = "FAIL"
            bad.append("%s 对侧权重 %.4f > %.3f（%d 顶点）" % (sd, cross, cm, m.get("cross_verts", -1)))
        if limb > lm:
            state = "FAIL"
            bad.append("%s 同侧他肢权重 %.3f > %.2f（%d 顶点）" % (sd, limb, lm, m.get("limb_verts_gt2", -1)))
        if cmed < c:
            state = "FAIL"
            bad.append("%s 本链权重中位 %.2f < %.2f（假死）" % (sd, cmed, c))
        p05, low = float(m.get("chain_p05") or 1.0), float(m.get("chain_low_share") or 0.0)
        if p05 < WEIGHT_PURITY["chain_p05_min"] or low > WEIGHT_PURITY["chain_low_share_max"]:
            state = "FAIL"
            bad.append("%s 局部死区：本链 p05 %.2f / 低质顶点 %.1f%%（%d 个）"
                       % (sd, p05, low * 100, int(round(low * m["n"]))))
        rows.append({"side": sd, "cross_max": cross, "limb_max": limb, "torso_max": torso,
                     "chain_med": cmed, "p99_mm": m["p99_mm"], "state": state})
        if torso > WEIGHT_PURITY["torso_mass_warn"]:
            warn.append("%s 躯干扩散 %.2f（观察，不拦）" % (sd, torso))
        if cloth > WEIGHT_PURITY["torso_mass_warn"]:
            warn.append("%s 布料骨 %.2f（观察，不拦）" % (sd, cloth))
    if bad:
        return ("FAIL", "；".join(bad), rows)
    if skip and not rows:
        return ("SKIP_OR_BROKEN", "两侧都取不到样本：%s" % "，".join(skip), rows)
    why = "，".join("%s 对侧 %.4f/他肢 %.3f/本链 %.2f" % (
        r["side"], r["cross_max"], r["limb_max"], r["chain_med"]) for r in rows)
    if warn:
        why += "；" + "，".join(warn)
    if skip:
        return ("PASS-WARN", why + "；跳过 " + "，".join(skip), rows)
    return ("PASS", why, rows)


def cmd_wforeign(a) -> int:
    """肢体异链权重门禁（D_foreign 数值零 + 本链权重中位下限）。

    为什么不能只看 D_foreign：koharu 手部「手骨族权重中位 0.15、D_foreign 却是 0」——
    手根本没由手骨驱动，这时零残差是假绿（ADR §二十.103 五）。
    """
    out = Path(a.out) if a.out else REPORTS / "legacy" / ("wforeign_%s.json" % a.region)
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        out.unlink()
    except FileNotFoundError:
        pass
    env_note = "（采样前静音 action）"
    p = run_blender("foreign_weight_probe.py", [],
                    blend=a.blend, verbose=a.verbose, env={"REGION": a.region, "FOREIGN_OUT": str(out)})
    if _crash("异链权重探针", p, out):
        return 2
    rep = json.loads(out.read_text(encoding="utf-8"))
    state, why, rows = weight_purity_state(rep, a.cross_mass, a.limb_mass, a.chain_med)
    print(f"  异链权重[{a.region}] {state}：{why} → {out.name}{env_note}")
    if rows:
        print("    旁证 D_foreign p99 " + "/".join("%s %.2fmm" % (r["side"], r["p99_mm"]) for r in rows)
              + "（mm 随探针幅度变化，只作可读旁证，不进判据）")
    if state in ("FAIL", "SKIP_OR_BROKEN") and getattr(a, "mode", "fail") == "fail":
        return 1
    return 0


def cmd_intake(a) -> int:
    """下载目录进门分析（`122`）：散件/zip 落 Downloads 待认领时的快速层；已知资产+批变体走 genintake。"""
    import intake_watch
    argv = []
    if a.file:
        argv += ["--file", str(a.file)]
    elif a.dir:
        argv += ["--dir", str(Path(a.dir).expanduser())]
    if getattr(a, "loop", 0):
        argv += ["--loop", str(a.loop)]
    if a.state:
        argv += ["--state", str(a.state)]
    return intake_watch.main(argv)


def cmd_newasset(a) -> int:
    """一键建资产脚手架（`142` E6）：按 138 槽位 + 124 命名规范 mkdir，说明.md 指 S0。"""
    import new_asset
    argv = [a.name]
    for flag, key in (("--series", "series"), ("--outfit", "outfit"), ("--target", "target"),
                      ("--format", "fmt"), ("--source", "source"), ("--plan", "plan")):
        v = getattr(a, key, None)
        if v:
            argv += [flag, str(v)]
    if a.multi:
        argv += ["--multi"]
    if a.dry:
        argv += ["--dry"]
    if getattr(a, "root", None):        # 12-04：此前 run.py 收了 --root 却从不转发（死参数）
        argv += ["--root", str(a.root)]
    return new_asset.main(argv)


def cmd_outfit_new(a) -> int:
    """新增服装层脚手架（138 / S0 收件前）：建槽位 + 归位权威源立绘 + 登记 refs。"""
    import outfit_new
    argv = [a.asset, a.outfit]
    if a.art:
        argv += ["--art", a.art]
    for x in (a.extra or []):
        argv += ["--extra", x]
    if a.root:
        argv += ["--root", str(a.root)]
    if a.ledger:
        argv += ["--ledger", str(a.ledger)]
    if a.write:
        argv += ["--write"]
    return outfit_new.main(argv)


def cmd_material(a) -> int:
    """标素材 / 摘素材标记（A7，docs/1006 §四）：写/删资产根 素材.json。

    NOT_DELIVERED 挂黄 = 外来 GLB 未过闸，此前「或明确标为素材」只有文字没有出口——
    分不清素材件 vs 待验收件（所长/百可花/蕾娜/静羽 12-02 实测）。本命令是唯一写入口：
    写入即生效（status 秒级重算），`--remove` 删标记回验收轨。
    """
    from datetime import datetime
    d = Path(a.path).resolve()
    if a.asset:
        d = d / a.asset
    if not d.is_dir():
        print(f"[material] 资产目录不存在：{d}")
        return 1
    mark = d / status_scan.MATERIAL_FILE
    if a.remove:
        if mark.is_file():
            # 留证后删（评审 A7-F4）：reason 是人工判断、素材.json 又不进备份链——
            # 与 manifest「重跑不洗掉手工条目」同谨慎度，直接 unlink = 分诊依据永久丢失。
            try:
                old = json.loads(mark.read_text(encoding="utf-8"))
                print(f"[material] 原标记内容：{json.dumps(old, ensure_ascii=False)}")
            except Exception as e:
                print(f"[material] 原标记不可读（{e}），仍按指示删除")
            mark.unlink()
            print(f"[material] 已摘素材标记：{status_scan.MATERIAL_FILE}（回验收轨：S1 起验收）")
            return 0
        print(f"[material] 本来就没有素材标记：{d.name}")
        return 0
    doc = {"asset": d.name, "material": True,
           "reason": a.reason or "",
           "marked": datetime.now().astimezone().isoformat(timespec="seconds")}
    mark.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[material] 已标素材：{d.name}/{status_scan.MATERIAL_FILE}")
    print("  status 重算后 NOT_DELIVERED 黄旗消音；出库前用 --remove 摘掉重新过闸。")
    return 0


def cmd_vrm(a) -> int:
    """VRM 1.0 骨名映射注入（ADR-001 S6 样板，docs/728）：给已导出的 rigged GLB
    纯 Python 注入 `VRMC_vrm` 扩展（DEF-* → 52 语义骨），不动几何/权重/动画。
    验收口径：注入后重跑 `glb_probe.py --poses` 数字应与注入前逐毫一致。"""
    import vrm_inject
    return vrm_inject.inject(Path(a.glb), Path(a.out), a.name or Path(a.glb).stem,
                             a.author, verbose=a.verbose)


_TEST_TIMEOUT = 600   # 单件上限（秒）：全套约 26s，超 10 分钟只可能是挂住


#: 只有 Blender 里才有的模块：本机缺它们**不等于**"没判成"，因为本仓另有 Blender 容器跑这批。
#: 不在这个表里的缺模块（numpy / PIL …）是本机可装的，那就是真的"没判成"。
BLENDER_ONLY = {"bpy", "bpy_extras", "mathutils", "bmesh", "gpu", "bgl"}


def _selftest_ran(out: str) -> bool:
    """这份输出里 unittest 到底跑没跑测试。

    判据是 unittest 自己的总结行（`Ran N test(s)` / `FAILED (`）——它只在测试真执行后出现。
    模块顶层 `import bpy` 崩掉的那种没有总结行，所以「没跑」与「跑了但红」从此可分。
    """
    return bool(re.search(r"^Ran \d+ tests? in ", out, re.M)) or "FAILED (" in out


def _selftest_classify(rc: int, out: str):
    """一行的判词：(mark, module)。

    `mark`：ok / skip（缺依赖，未跑）/ bad（红）。
    缺依赖只在**测试没跑起来**时成立（`_selftest_ran` 为假）——否则测试体里的懒导入
    `import x` 一崩，就把一条真红永久压进「未跑」（2026-12-12 负控实测：懒导入 + 断言失败
    的 rc=1 会被归 env-miss，然后 rc 又从 1 退到 2）。
    """
    if rc == 0:
        return "ok", None
    dep = re.search(r"ModuleNotFoundError: No module named '([\w.]+)'", out)
    if dep and not _selftest_ran(out):
        return "skip", dep.group(1)
    return "bad", None


def _selftest_verdict(total: int, bad, envmiss):
    """selftest 的三桶读数 + 退出码（纯函数，便于钉住语义）。

    - 通过 = 判过的 - 红的；分母永远用**全部**测试件（旧版把"没跑成"从分母减掉，
      读数于是变成「整批通过」——9 个测试一行没执行也照样绿）；
    - rc：有红 → 1；缺的是本机可装的东西 → **2（没判成）**；只缺 Blender 专属模块 → 0，
      但覆盖数照实印（这批要在 Blender 容器里跑，本机永远跑不了，钉成 2 只会逼人加豁免）。
    """
    judged = total - len(envmiss)
    passed = judged - len(bad)
    line = f"selftest：判了 {judged}/{total}，通过 {passed}/{judged}"
    unknown = [m for _n, m in envmiss if m not in BLENDER_ONLY]
    if bad:
        return 1, line
    if unknown:
        return 2, line
    return 0, line


def _run_probe(strict: bool = False) -> int:
    """跑 gate_mutation_probe（子进程，隔离子进程级缓存与 sw），落 baselines/probe_report.json。

    为什么单独起进程而不是 import：探针要动 `toollint_rules` 的模块级缓存与
    `_TRACKED_CACHE` 之类的进程内状态，跟 selftest 同一进程跑会互相污染观测值。
    """
    cmd = [sys.executable, str(HERE / "gate_mutation_probe.py"), "-q"]
    if strict:
        cmd.append("--strict")
    try:
        r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=300)
    except subprocess.TimeoutExpired:
        print("  × 探针超时 >300s")
        return 124
    tail = [ln for ln in ((r.stdout or "") + (r.stderr or "")).splitlines() if ln.strip()]
    for ln in tail[-8:]:
        print("  " + ln)
    return r.returncode


def cmd_selftest(a) -> int:
    """跑 `_rigcheck/test_*.py`（R31-F3：这批件此前只在注释里被引用，没有任何执行入口）。

    **cwd = 主仓根**：test_stage_strategies / test_variant_scan 按 `_rigcheck/reports/...`
    取真树，在工具仓目录里跑会读不到件（实测一个报 `_rigcheck/_rigcheck/reports/status.json`
    不存在、一个报「只命中 0/12 件」——都是 cwd 假设，不是判据错）。
    一次跑全并汇总（别学旧的逐条 fail：修一条才看见下一条）。
    """
    files = sorted([p for p in HERE.glob("test_*.py")] +
                   [p for p in (HERE / "tests").glob("test_*.py")])
    # 2026-12-11：`_rigcheck/tests/` 下的 8 个 test_*.py 此前没有任何执行入口（只被注释引用过），
    # 与 R31-F3 修的是同一个病，只是漏了一层目录。接进来当场就红了一条真缺陷（见 docs/2026-12-11 D-15）。
    if a.only:
        files = [p for p in files if a.only in p.name]

    if not files:
        print(f"× 没找到测试件（--only={a.only} 过滤后为空）")
        return 1
    # 2026-12-11：test_*.py 全部搬进 tests/ 后，脚本自身目录不再是工具仓根，
    # 单靠 sys.path[0] 导入不到兄弟模块；显式把工具仓根挂上 PYTHONPATH（子件里自己插的那份照旧生效）。
    env = dict(os.environ, PYTHONIOENCODING="utf-8",
               PYTHONPATH=os.pathsep.join([str(HERE)] + ([os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else [])))
    rows, bad, envmiss = [], [], []
    t_all = time.time()
    for p in files:
        t0 = time.time()
        try:
            r = subprocess.run([sys.executable, str(p)], cwd=str(ROOT), env=env,
                               capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=_TEST_TIMEOUT)
            rc, out = r.returncode, (r.stdout or "") + (r.stderr or "")
        except subprocess.TimeoutExpired:
            rc, out = 124, f"超时 >{_TEST_TIMEOUT}s"
        tail = [ln.strip() for ln in out.splitlines() if ln.strip()]
        digest = tail[-1][:78] if tail else "（无输出）"
        # 缺依赖（bpy 只在 Blender 里）不是红：归「未跑」，单列出来，
        # 否则 126/128 会被读成「有两处回归」，而实际这两件一行都没执行。
        kind, mod = _selftest_classify(rc, out)
        mark = {"ok": "✓", "skip": "·", "bad": "✗"}[kind]
        rows.append((p.name, rc, time.time() - t0, mark, digest))
        if kind == "bad":
            bad.append(p.name)
        elif kind == "skip":
            envmiss.append((p.name, mod))
        print(f"  {mark} {p.name:<24} rc={rc:<4} {time.time() - t0:5.1f}s  {digest}")
        if rc and a.verbose:
            for ln in tail[-25:]:
                print("      " + ln)
    rc, line = _selftest_verdict(len(files), bad, envmiss)
    print(f"\n{line}（cwd=主仓根，共 {time.time() - t_all:.0f}s）")
    if envmiss:
        # 「未跑」不是「通过」：分母里留着它们，rc 也照 2 报（2026-12-11，§10.6 第 3 条）。
        # 旧版把 envmiss 从分母里减掉，于是 9 个测试一行没执行，读数照样是「整批通过」。
        print("· 缺依赖未跑（不算通过；Blender 专属模块除外，那批在容器里跑）："
              + ", ".join(f"{n}（{m}）" for n, m in envmiss))
    if bad:
        print("× 未通过：" + ", ".join(bad))

    # 判据变异探针：测试件里已含探针**自证**（探针会不会抓死判据/误报），
    # 这里是另一层——跑一遍真实探针并落机器可读报告，回答「46 项判据今天的有效性状态」。
    # 不放进 pre-commit：pre-commit 的职责是拦住本次提交引入的已知问题，
    # 探针的职责是证明检查体系本身还有效，两者节拍不同（用户 2026-12-13 拍板）。
    print()
    prc = _run_probe(a.probe_strict)
    if bad or prc:
        return 1 if bad else prc
    return rc


def cmd_entrycheck(a) -> int:
    return _gate("entrycheck", a, lambda: _entrycheck_body(a))


def _entrycheck_body(a) -> int:
    """入口收敛守卫（docs/1020）：AGENTS 只许是红线，skill 才是操作事实源。

    E1 AGENTS ≤70 行 / E2 主 skill 有「三层事实源」声明 / E3 references 链接闭合 /
    E4 AGENTS 无操作代码块。任一不过退 1，防止操作手册慢慢长回 AGENTS。
    """
    import entry_check

    rows = entry_check.check(Path("."))
    bad = 0
    print(f"== 入口收敛守卫 (rev {entry_check.ENTRY_REV}) ==")
    for code, name, ok, msg in rows:
        print(f"  [{'OK' if ok else 'FAIL'}] {code} {name}：{msg}")
        bad += 0 if ok else 1
    print(f"  判词: {'ENTRY_OK' if not bad else 'ENTRY_DRIFT'}")
    return 0 if not bad else 1


def _auto_refs(model_path, views):
    """按资产槽位选参考图：三视图输入源（逐视角，生成输入）→ 整件三视图 → 权威源立绘。

    docs 槽位口径：`三视图输入源/` 是逐视角生成输入；`整件三视图/` 是合成拼图、只给人看；
    `权威源立绘/` 只做配色/配饰核对。能拿到逐视角文件就不该拿拼图或立绘。
    """
    from pathlib import Path as _P
    p = _P(model_path).resolve()
    parts = p.parts
    ref_root = None
    roots = [Path.cwd()] + [q for q in Path.cwd().parents[:5]]
    for i in range(len(parts) - 1):
        for root in roots:
            a = root / "rigcheck-assets" / parts[i] / parts[i + 1]
            if (a / "参考图").is_dir():
                ref_root = a / "参考图"
                break
        if ref_root:
            break
    if ref_root is None:
        return [], "模型不在资产目录内"

    views_dir = ref_root / "三视图输入源"
    out = []
    for v in [x.strip() for x in views.split(",") if x.strip()]:
        cands = {"front": ["front.png"], "back": ["back.png"],
                 "side": ["left.png", "right.png"]}.get(v, ["front.png"])
        hit = next((views_dir / c for c in cands if (views_dir / c).is_file()), None)
        if hit:
            out.append((v, str(hit)))
    if out:
        return out, "三视图输入源"
    sheet_dir = ref_root / "整件三视图"
    sheets = sorted(sheet_dir.glob("*.png")) if sheet_dir.is_dir() else []
    if len(sheets) == 1:
        return [(v, str(sheets[0])) for v in views.split(",")], "整件三视图(单图)"
    art_dir = ref_root / "权威源立绘"
    arts = sorted(art_dir.glob("*.png")) if art_dir.is_dir() else []
    if len(arts) == 1:
        return [("front", str(arts[0]))], "权威源立绘(仅正面)"
    return [], "未找到可用参考图"


def cmd_viewcompare(a) -> int:
    """多版对比拼图：参考图顶行 + 每版一行（技能包 s3-variant-selection 的唯一入口）。

    此前技能包教人直接 `blender -b -P _rigcheck\\view_compare.py`，脚本没有子命令、
    也不在 TOOLS 台账里——「技能包在用的东西，仓库不知道它是谁」。本命令把它转正。
    """
    argv = []
    if a.models:
        argv += ["--models", *a.models]
    if getattr(a, "ref_auto", False) and a.models and not (a.ref_front or a.ref_back):
        refs, src = _auto_refs(a.models[0], a.views)
        if refs and src == "三视图输入源":
            argv += ["--refs", *[r for _, r in refs]]
            print("REF_AUTO 用 %s：%s" % (src, "，".join(v for v, _ in refs)))
        elif refs and "(单图)" in src:
            # 拼图不能按视角对位，退回单张置顶（明确打印，避免误读成逐视角）
            argv += ["--ref-front", refs[0][1]]
            print("REF_AUTO 只有拼图（%s），置顶单张；要看逐视角请补 三视图输入源/" % src)
        elif refs:
            argv += ["--ref-front", refs[0][1]]
            print("REF_AUTO 只有%s：%s" % (src, refs[0][1]))
        else:
            print("REF_AUTO 无参考：%s" % src)
    for flag, val in (("--glob", a.glob), ("--ref-front", a.ref_front),
                      ("--ref-back", a.ref_back), ("--views", a.views),
                      ("--front-axis", a.front_axis)):
        if val:
            argv += [flag, val]
    argv += ["--outdir", a.outdir, "--mode", a.mode, "--size", str(a.size)]
    p = run_blender("view_compare.py", argv, keep=("VIEW", "grid", "NO_OUTPUT"), verbose=a.verbose)
    grid = Path(a.outdir) / "view_compare_grid.png"
    if p.returncode == 0 and grid.exists() and a.models:
        n = len(a.models)
        note = ("行 1-%d = 模型，末行 = 参考图" % n) if n > 1 else "行 1 = 模型，行 2 = 参考图"
        zh = {"front": "正面", "back": "背面", "side": "侧面", "q34": "斜前", "q34b": "斜后", "top": "俯视"}
        cols = [zh.get(v.strip(), v.strip()) for v in a.views.split(",") if v.strip()]
        cells = []
        for i, name in enumerate(cols):
            cells.append((name, i / len(cols), (i + 1) / len(cols)))
        annotate_cells(grid, cells, note=note, pos="top")
    return min(p.returncode, 2)


def cmd_archive(a) -> int:
    """退役候选与归档（docs/797 §五）：--list 只读；给 stem 才 git mv 到 legacy/。"""
    import archive
    argv = ["--list"] if a.list else []
    argv += a.stems or []
    return archive.main(argv)


def cmd_guard(a) -> int:
    """仓库级守卫编排（docs/796）：注册表逐个跑，一张总表，聚合退出码。"""
    import guard
    argv = []
    if getattr(a, "fast", False):
        argv.append("--fast")
    if getattr(a, "only", None):
        argv += ["--only", a.only]
    return guard.main(argv)


def cmd_freeze(a) -> int:
    """三份冻结名单的体检与裁剪（D12）：缺项率 = 名单在豁免旧账的比例。"""
    import freeze_prune
    argv = []
    if getattr(a, "check", False):
        argv.append("--check")
    if getattr(a, "prune", False):
        argv.append("--prune")
    if getattr(a, "write", False):
        argv.append("--write")
    if getattr(a, "json_out", None):
        argv += ["--json-out", a.json_out]
    return freeze_prune.main(argv)


def cmd_ledger(a) -> int:
    """账仓健康读数（D11）：只读判词，不替人提交；--check 供钩子/doctor 取 rc。"""
    import ledger
    argv = []
    if getattr(a, "check", False):
        argv.append("--check")
    if getattr(a, "json_out", None):
        argv += ["--json", a.json_out]
    if getattr(a, "list_missing", False):
        argv.append("--list-missing")
    if getattr(a, "growth", False):
        argv += ["--growth", "--days", str(a.days), "--top", str(a.top)]
    return ledger.main(argv)


def cmd_snapshot(a) -> int:
    """闸门读数快照 + 差集（只读归因：变了哪项、落在谁的域）。"""
    import gate_snapshot
    argv = []
    if getattr(a, "dry_run", False):
        argv.append("--dry-run")
    if getattr(a, "show", False):
        argv.append("--show")
    if getattr(a, "json_out", None):
        argv += ["--json", a.json_out]
    return gate_snapshot.main(argv)


def cmd_tools(a) -> int:
    """脚本登记（规则 17 的执行端）：先验入口，再决定能不能写名单。"""
    import tool_registry
    if getattr(a, "tree", False):
        return tool_registry.tree(getattr(a, "family", "") or "", verbose=a.verbose)
    if getattr(a, "draft", False):
        return tool_registry.draft_all()
    stem = getattr(a, "register", None)
    if stem:
        ok, msg = tool_registry.register(stem, freeze=getattr(a, "freeze", False),
                                         why=getattr(a, "why", "") or "")
        print(msg)
        return 0 if ok else 1
    return tool_registry.render()


def cmd_spec(a) -> int:
    """判据口径唯一出口（docs/795）：常量从脚本 AST 读，文档只引用。"""
    import spec
    argv = (["--md"] if getattr(a, "md", False)
            else ["--check"] if getattr(a, "check", False)
            else ["--selfcheck"] if getattr(a, "selfcheck", False) else [])
    return spec.main(argv)


def cmd_skelbuild(a) -> int:
    """无骨架 → 从几何建骨（U2 前置，docs/.agents/skills/rig-binding/references/u2-build-from-geometry）。

    为什么需要单独入口：U2a 的 cover/solid/limbprobe 都要求**已经有一具骨架**；切件零骨架时
    没有命令可跑，历史结果是有人手搓骨链、绕开台账（2026-12-11）。本命令只做一件事：
    按 TOOLS 台账起 builder，参数原样透传，退出码原样返回。
    只产出骨位，不建 Armature、不绑权重——**不等于绑定完成**。
    """
    from rigcheck_tools import TOOLS
    tpl = a.builder
    meta = TOOLS.get(tpl)
    if not meta:
        print(f"× 未收编的 builder：{tpl}（清单见 run.py toollint）")
        return 2
    if tpl == "rig_stub":
        args = [a.inp, "--preset", a.preset, "--weight", a.weight, "--out", a.out]
        if a.chain_n:
            args += ["--chain-n", str(a.chain_n)]
        if a.json:
            args += ["--json", a.json]
        return run_blender(meta["file"], args, label=tpl, verbose=a.verbose).returncode
    if tpl == "rig_from_obj":
        args = [a.inp] + (["--save", a.out] if a.out else []) + (["--render", a.render] if a.render else [])
        return run_blender(meta["file"], args, label=tpl, verbose=a.verbose).returncode
    if tpl == "rig_build_lian":
        args = [a.inp, a.out, a.render or str(Path(a.out).parent / "skel_shots")]
    else:
        args = [a.inp, a.out] + (["--render", a.render] if a.render else [])
    return run_blender(meta["file"], args, label=tpl, verbose=a.verbose).returncode


def cmd_raw_cli(argv: list[str]) -> int:
    """手写切参数（不用 argparse）：`nargs=REMAINDER` 会把 `--blend X` 吞进 rest，
    实测结果是 blend=None → Blender 静默起空场景 → 脚本 IndexError（12-06 撞了两次）。
    raw 的语法就三条（tool / --blend / -- 透传），手写比调教 argparse 便宜。
    """
    tool, blend, verbose = None, None, False
    rest: list[str] = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--":
            rest = argv[i + 1:]
            break
        if a in ("-v", "--verbose"):
            verbose = True
        elif a == "--blend":
            blend = argv[i + 1] if i + 1 < len(argv) else None
            i += 1
        elif a.startswith("--blend="):
            blend = a.split("=", 1)[1]
        elif tool is None:
            tool = a
        else:
            rest.append(a)
        i += 1
    if not tool:
        print("用法：run.py raw <tool> [--blend X] [-v] -- [脚本参数…]")
        return 2
    return cmd_raw(argparse.Namespace(tool=tool, blend=blend, rest=rest, verbose=verbose))


def cmd_raw(a) -> int:
    """通用启动器：按 `rigcheck_tools.TOOLS` 的 runner 起一个「没有独立子命令」的直跑件。

    为什么有它：001 手册在用的 11 件（错绑定位五件 + 专项 probe 六件）只有台账、没有 parser；
    逐个写 11 个 parser 是纯样板。raw 只做「按台账拼命令 + 打印」，不带任何判据——
    输出与直接跑脚本逐字相同，退出码原样透传（`rc=2` 仍是硬失败）。

        run.py raw bone_extent --blend x.blend -- --all
        run.py raw part_peek -- --obj x.obj
    """
    from rigcheck_tools import TOOLS
    meta = TOOLS.get(a.tool)
    if not meta:
        print(f"× 未知工具 {a.tool}：只有 TOOLS 登记过的才走 raw（清单见 run.py toollint）")
        return 2
    rest = [x for x in (a.rest or []) if x != "--"]
    try:
        kind = runner_kind(meta)          # 词表归一在 rigcheck_tools（九个别名→七个 kind）
    except ValueError as e:
        # 台账写了未知 runner：raw 的契约是「用法错 → rc 2」，不是抛 traceback（test_raw 钉着这条）。
        # runner_kind 改成未知值直接 raise 之后，这里没接住，29 个半出口之外又漏了一个边界。
        print(f"× {a.tool} 的 runner={meta.get('runner')!r} 无法识别（{e}）")
        return 2
    if kind == "python":
        p = run_py(a.tool, rest, label=a.tool, verbose=a.verbose)   # run_py 自己按 TOOLS 名解析文件
    elif kind in BLENDER_KINDS:
        p = run_blender(meta["file"], rest, blend=a.blend, label=a.tool, verbose=a.verbose)
    else:
        print(f"× {a.tool} 的 runner={meta.get('runner')!r}（kind={kind}）不是可直跑的命令行工具"
              f"（raw 只认 python / blender_file / blender_script）")
        return 2
    return p.returncode


def _res_rank(dirname: str) -> int:
    """贴图包分辨率偏好：2K 默认（用户口径），无标注次之，4K/8K 最后。"""
    d = dirname.upper()
    if "8K" in d:
        return 3
    if "4K" in d:
        return 2
    if "2K" in d:
        return 0
    return 1


def find_texpacks(asset_dir: Path) -> list[dict]:
    """扫「贴图生成*」目录，按通道识别返回候选包（纯文件系统，不开 Blender）。

    命名变体实测有四种：
      X-v1_<name>_basecolor.jpg / X-v1_tripo_rgb_<uuid>.jpg / X-v1_tripo_normal_<uuid>.jpg
      <name>_副本_basecolor.jpg / _normal.png
    所以按「子串」认通道，不按固定模板。
    """
    out = []
    if not asset_dir.exists():
        return out
    # 「贴图生成*」优先；再补「智能网格」（有的件四张图就在 mtl 同目录，如丛雨制服 4K）
    dirs = sorted(asset_dir.rglob("贴图生成*"))
    dirs += [d for d in sorted(asset_dir.rglob("智能网格")) if d.is_dir()]
    for tp in dirs:
        if not tp.is_dir():
            continue
        ch = {}
        for f in tp.iterdir():
            if f.suffix.lower() not in (".jpg", ".jpeg", ".png"):
                continue
            n = f.name.lower()
            if "basecolor" in n or "_rgb" in n or "albedo" in n:
                ch.setdefault("basecolor", f)
            elif "normal" in n or "_nrm" in n:
                ch.setdefault("normal", f)
            elif "rough" in n:
                ch.setdefault("rough", f)
            elif "metal" in n:
                ch.setdefault("metal", f)
        if ch:
            out.append({"dir": tp, "name": tp.name, "channels": ch,
                        "n": len(ch), "rank": _res_rank(tp.name)})
    # 通道全的优先，其次分辨率偏好
    out.sort(key=lambda x: (-x["n"], x["rank"], str(x["dir"])))
    return out


def _pack_scope(pack_dir: Path, root: Path) -> str:
    """贴图包属于哪套服装；挂在资产层（生成源/参考图）的直接返回 ""。

    用来挡「校服拿到和服贴图」：包在 `私服/生成源/贴图生成*` 时 scope="私服"，
    与「制服」不符就拒。而芦花/莲那种包直接在 `生成源（tripo3d-p2）/贴图生成*`，
    scope="" —— 属于资产层，任何服装都可用。
    """
    try:
        rel = Path(pack_dir).relative_to(root).parts
    except ValueError:
        return ""
    if len(rel) < 2:
        return ""
    first = rel[0]
    if first.startswith(("生成源", "参考图")):
        return ""
    return first


def _dump_glb_channels(g: Path) -> dict:
    """把 glb 内嵌贴图导成 {通道名: 文件}；导不出返回 {}。

    单独拆出来是为了可测：子进程解析真 glb，测试里换成桩即可。
    """
    import subprocess
    import tempfile
    tmp = Path(tempfile.mkdtemp(prefix="texdump_"))
    r2 = subprocess.run([sys.executable, str(HERE / "glb" / "glb_tex_dump.py"),
                         str(g), "--outdir", str(tmp)],
                        capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r2.returncode != 0:
        return {}
    return {q.stem: q for q in tmp.iterdir() if q.suffix.lower() in (".jpg", ".png", ".webp")}


def texlink_plan(blend: Path):
    """选包 + 组 tex_link.py 参数（纯文件系统）。

    返回 (pick, args)；找不到包返回 (None, None) —— 纯色件不是错误。
    供 `texlink` 与 `relink --write` 共用，避免两处各写一遍选包逻辑。
    """
    parts = Path(blend).parts
    if "rigcheck-dist" not in parts:
        return None, None
    i = parts.index("rigcheck-dist")
    asset = parts[i + 1]
    outfit = parts[i + 2] if len(parts) > i + 3 else ""
    root = ROOT / "rigcheck-assets" / asset
    odir = root / outfit
    cands = find_texpacks(odir)
    if not cands:
        # 回退到资产层时按「包所属服装」过滤：资产层（生成源/参考图）的包通用，
        # 别的服装目录里的包一律拒——否则校服会拿到和服贴图（12-06 实测踩过）。
        cands = [c for c in find_texpacks(root)
                 if _pack_scope(c["dir"], root) in ("", outfit)]
    if cands:
        pick = cands[0]
        args = []
        for k in ("basecolor", "normal", "rough", "metal"):
            f = pick["channels"].get(k)
            if f:
                args += [f"--{k}", str(f)]
        return pick, args
    # 兜底（docs/810）：贴图只嵌在原始 GLB 里（实测鞍马小春），从 glb 的 BIN chunk 导出
    # 先看 blend 自己所在的目录：交付件的 glb 就在 rigcheck-dist 侧，不在 rigcheck-assets。
    # 只搜 assets 会漏（2026-12-07 实测：小春明明有 12.8MB 带图 glb，却报「没有内嵌贴图的 glb」）。
    cands_glb = sorted(Path(blend).parent.rglob("*.glb"))
    for g in (cands_glb or sorted((root / outfit).rglob("*.glb")) or sorted(root.rglob("*.glb"))):
        ch = _dump_glb_channels(g)
        if ch:
            pick = {"name": f"内嵌 {g.name}", "dir": g, "channels": ch, "n": len(ch), "rank": 1}
            args = []
            for k in ("basecolor", "normal", "mr"):
                if k in ch:
                    args += [f"--{k}", str(ch[k])]
            return pick, args
    return None, None


def cmd_texlink(a) -> int:
    """按 tripo 原生「贴图生成*」包，给 blend 材质补齐 PBR 四通道并打包。

    默认**只报**（挑哪个包、四个通道各指向哪个文件），`--apply` 才开 Blender 接节点，
    且必须给 `--out` 另存——不动原 blend。
    贴图位置不在「智能网格」，实测 11 个服装有 15 个包（13 包 4 图齐全）。
    """
    from pathlib import Path as _P
    blend = _P(a.blend)
    parts = blend.parts
    if "rigcheck-dist" not in parts:
        _die(f"--blend 不在 rigcheck-dist 下：{blend}")
    i = parts.index("rigcheck-dist")
    asset = parts[i + 1]
    outfit = parts[i + 2] if len(parts) > i + 3 else ""
    root = ROOT / "rigcheck-assets" / asset
    cands = find_texpacks(root / outfit) or [
        c for c in find_texpacks(root) if _pack_scope(c["dir"], root) in ("", outfit)]
    for c in cands:
        miss = [k for k in ("basecolor", "normal", "rough", "metal") if k not in c["channels"]]
        print(f"  {c['name']:<24} {c['n']} 图  rank={c['rank']}  缺 {','.join(miss) or '无'}")
    pick, targs = texlink_plan(blend)
    if pick is None:
        print(f"texlink：{asset} / {outfit} 既没有「贴图生成*」包，也没有内嵌贴图的 glb"
              f"（纯色件或未生成）")
        return 1 if a.strict else 0
    print(f"\n选用：{pick['name']}")
    if pick.get("rank", 1) >= 2:
        print(f"  ⚠ 该件没有 2K 版（只有 {pick['name']}）——超出「2K 默认」口径，"
              f"若用于交付需注明分辨率（docs/809）")
    for k in ("basecolor", "normal", "rough", "metal"):
        print(f"  {k:<10} {pick['channels'].get(k, '（缺）')}")
    if not a.apply:
        print("\n（只报。加 --apply --out /tmp/x.blend 才真接节点）")
        return 0
    if not a.out:
        _die("--apply 必须给 --out（另存，不动原 blend）")
    r = run_blender("tex_link.py", ["--out", str(a.out)] + targs, blend=blend, label="tex_link")
    return r.returncode


def _img_size(p: Path):
    """读 jpg/png 实际像素（只读文件头，不解码）。返回 (w,h) 或 None。"""
    import struct as _st
    b = p.read_bytes()[:2_000_000]
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        w, h = _st.unpack(">II", b[16:24])
        return w, h
    if b[:2] == b"\xff\xd8":
        i = 2
        while i < len(b) - 9:
            if b[i] != 0xFF:
                i += 1
                continue
            mk = b[i + 1]
            if mk in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                h, w = _st.unpack(">HH", b[i + 5:i + 9])
                return w, h
            i += 2 + _st.unpack(">H", b[i + 2:i + 4])[0]
    return None


def texstamp_block(blend: Path):
    """算一件资产该记的 `glb_tex` 块：用哪套包 + 实际分辨率 + 各通道 sha256。

    为什么有（docs/811）：重建结果取决于「用哪套贴图」，而账里没有这个字段——
    同件有 2K/4K/8K 三套时，重建选哪套取决于目录名排序。记下来才能复现。
    """
    import hashlib
    pick, _ = texlink_plan(blend)
    if pick is None:
        return None
    ch = pick["channels"]
    chans = {}
    for k in ("basecolor", "normal", "rough", "metal", "mr"):
        f = ch.get(k)
        if not f:
            continue
        wh = _img_size(f)
        chans[k] = {
            "res": f"{wh[0]}x{wh[1]}" if wh else "",
            "sha256": hashlib.sha256(Path(f).read_bytes()).hexdigest(),
        }
    # 顶层 res 只表示 basecolor；包内各通道分辨率可以不同
    # （芦花 8Kpbr 实测：basecolor 8192²、normal/mr 4096²）。
    res = (chans.get("basecolor") or {}).get("res") or next(
        (v["res"] for v in chans.values() if v["res"]), "")
    return {"pack": pick["name"], "res": res, "channels": chans}


def cmd_texstamp(a) -> int:
    """给 `asset.json` 补 `files.glb_tex`（用哪套贴图 / 实际分辨率 / 各通道 sha）。

    默认**只报**并打印建议块；`--json` 落一份建议清单；`--write` 才写回，
    且先备份 `.bak`。不动 blend、不动 glb。
    """
    dist = ROOT / "rigcheck-dist"
    out, plan = [], {}
    for aj in sorted(dist.glob("*/asset.json")):
        try:
            doc = json.loads(aj.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            print(f"  ! {aj.parent.name} 账读不出：{str(e)[:50]}")
            continue
        fs = doc.get("files") or {}
        pairs = [("主", fs.get("blend"), fs)]
        for k, v in (fs.get("outfits") or {}).items():
            pairs.append((k, (v or {}).get("blend"), v or {}))
        for tag, b, node in pairs:
            if not b:
                continue
            bp = dist / b
            if not bp.exists():
                continue
            blk = texstamp_block(bp)
            name = aj.parent.name
            if blk is None:
                print(f"  {name} / {tag:<6} 无贴图包")
                continue
            old = node.get("glb_tex")
            st = "一致" if old == blk else ("待改" if isinstance(old, dict) else "待补")
            out.append((name, tag, blk, st))
            if st != "一致":
                plan.setdefault(name, {})[tag] = blk
            mixed = {v["res"] for v in blk["channels"].values() if v["res"]}
            note = "" if len(mixed) <= 1 else "  混装 " + "/".join(sorted(mixed))
            bc = (blk["channels"].get("basecolor") or {}).get("sha256", "-")[:10]
            print(f"  {name} / {tag:<6} {blk['pack']:<22} {blk['res']:<11} "
                  f"通道 {len(blk['channels'])}  base={bc}{note}  [{st}]")
    n_yi = sum(1 for r in out if r[3] == "一致")
    n_bu = sum(1 for r in out if r[3] == "待补")
    n_gai = sum(1 for r in out if r[3] == "待改")
    print(f"\n一致 {n_yi} / 待补 {n_bu} / 待改 {n_gai}")
    if a.json:
        Path(a.json).write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"建议清单 → {a.json}")
    if a.write:
        n = 0
        for aj in sorted(dist.glob("*/asset.json")):
            name = aj.parent.name
            if name not in plan:
                continue
            doc = json.loads(aj.read_text(encoding="utf-8"))
            fs = doc.setdefault("files", {})
            for tag, blk in plan[name].items():
                node = fs if tag == "主" else fs.setdefault("outfits", {}).setdefault(tag, {})
                node["glb_tex"] = blk
                n += 1
            bak = aj.with_suffix(".json.bak")
            bak.write_text(aj.read_text(encoding="utf-8"), encoding="utf-8")
            aj.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"已写回 {n} 处（备份 .json.bak）")
    else:
        print("（只报。加 --write 才写回 asset.json）")
    return 0


def tex_absence_verdict(stdout: str, blend: Path):
    """`images=0` 到底是「纯色件」还是「贴图丢了」——只有后者是错。

    2026-12-07 实测：交付版 ver3h 一个 image 数据块都没有，`TEX_SUMMARY images=0 missing=0`
    → texprobe rc 0，等于「零贴图的成品」一路绿灯过闸。判据改成：
    资产侧能找到贴图源（「贴图生成*」包或带图 glb）而 blend 里 0 张 → 硬失败。
    返回 (rc, msg)；rc 为 None 表示没这毛病。
    """
    import re
    m = re.search(r"TEX_SUMMARY images=(\d+) missing=(\d+)", stdout or "")
    if not m or int(m.group(1)) != 0:
        return None, ""
    pick, _ = texlink_plan(Path(blend))
    if pick is None:
        return None, ""           # 资产侧也没有贴图源 —— 纯色件，不算错
    return 2, (f"TEX_ABSENT|blend 里 0 张图，但资产侧有贴图源（{pick['name']}）"
               f"——交付会退成纯色。跑 `texlink --apply --out` 补图")


def cmd_texprobe(a) -> int:
    """blend 里的贴图还在不在（packed 或 size>0）。重导 GLB 前的门禁：
    图不在就导不出贴图，会把白模写进交付账（docs/808）。"""
    # 2026-12-11：读数落盘（--json）。此前 texprobe 是唯一跑完不留痕的 U1 门禁，
    # 下次没人证得出"贴图验过"（skillxref 的 ledger_gaps）。
    _args = ["--json", str(Path(a.json))] if getattr(a, "json", None) else []
    r = run_blender("tex_probe.py", _args, blend=Path(a.blend), label="tex_probe")
    rc, msg = tex_absence_verdict(r.stdout, Path(a.blend))
    if msg:
        print("  " + msg)
        return max(r.returncode, rc)
    return r.returncode


def cmd_texaudit(a) -> int:
    """贴图库存审计：每套服装有几个包、什么版本、多少分辨率、通道齐不齐（不开 Blender）。

    为什么（2026-12-14）：目录名已经不是判据——Tripo 原生贴图躺在 `智能网格/` 里，
    小春制服的贴图只内嵌在 `*-2k.glb`，`贴图生成（8Kpbr）` 里混着 4096。
    本命令只认字节（mtl + 图像头 + GLB material→texture→image），产出
    `reports/textures.json` 供 texprobe/status 复用。
    """
    import tex_audit
    argv = ["--root", str(a.path)]
    if getattr(a, "only", ""):
        argv += ["--only", a.only]
    if getattr(a, "json", None):
        argv += ["--json", str(a.json)]
    if getattr(a, "md", False):
        argv += ["--md", str(Path(a.json).with_suffix(".md"))]
    if getattr(a, "quiet", False):
        argv += ["--quiet"]
    if getattr(a, "verify_pair", None):
        argv = ["--verify-pair", *a.verify_pair]
    return tex_audit.main(argv)


def cmd_assetgate(a) -> int:
    """资产闸门：把「改名/贴图/工具/结论」四道现成检查收成一个入口（不开 Blender）。

    为什么（2026-12-14）：四仓各自提交成功 ≠ 语义一致。一次改名要连带 MTL、工具路径、
    审计基线、文档、结论台账；让每个人记 4 条命令，就等于没人跑。
    分级（别让历史债卡住无关提交）：
      BLOCK  贴图布局违规、工具台账红、结论台账错 —— 都是「这次改动造成的」
      WARN   贴图审计的既有红项；只有**新增**红项才升级 BLOCK
    """
    import subprocess, sys as _sys
    ok, blocks, warns = True, [], []

    def _run(label, argv, timeout=900):
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "") + (r.stderr or "")

    root = Path(a.path).resolve()
    here = Path(__file__).parent

    # 1) 贴图布局（改名闸）
    rc, out = _run("texnormalize", [_sys.executable, str(here / "tex_normalize.py"),
                                    "--root", str(root / "rigcheck-assets"), "--check"])
    if rc:
        ok = False
        blocks.append(("texnormalize", out.strip().splitlines()[-1] if out.strip() else f"rc={rc}"))
        print(f"[FAIL] texnormalize\n       {out.strip().splitlines()[-1] if out.strip() else ''}")
    else:
        print("[PASS] texnormalize")

    # 2) 工具台账（收编闸）
    rc, out = _run("toollint", [_sys.executable, str(here / "run.py"), "toollint", str(root)])
    if rc:
        ok = False
        blocks.append(("toollint", "见上方明细"))
        print("[FAIL] toollint")
    else:
        print("[PASS] toollint")

    # 3) 结论台账（证据闸）
    rc, out = _run("claim_ledger", [_sys.executable, str(here / "claim_ledger.py"), "check",
                                   "--file", str(root / "docs" / "claims" / "claims.jsonl"),
                                   "--md", str(root / "docs" / "claims" / "CLAIMS.md")])
    if rc:
        ok = False
        blocks.append(("claim_ledger", "结论台账有错（DUP/NO_REPLAY/STALE…）"))
        print("[FAIL] claim_ledger")
    else:
        print("[PASS] claim_ledger")

    # 4) 贴图审计：只把「新增红项」当阻断
    prev = set()
    prev_file = here / "reports" / "texture" / "textures.json"
    if prev_file.exists():
        try:
            import json as _json
            d = _json.loads(prev_file.read_text(encoding="utf-8"))
            for as_ in d.get("assets", []):
                for o in as_.get("outfits", []):
                    for r_ in o.get("red", []):
                        prev.add((as_["asset"], o["outfit"], r_["code"]))
        except Exception:
            prev = set()
    rc, out = _run("texaudit", [_sys.executable, str(here / "tex_audit.py"),
                                "--root", str(root / "rigcheck-assets"), "--quiet",
                                "--json", str(here / "reports" / "texture" / "textures.json")])
    cur = set()
    try:
        import json as _json
        d = _json.loads(prev_file.read_text(encoding="utf-8"))
        for as_ in d.get("assets", []):
            for o in as_.get("outfits", []):
                for r_ in o.get("red", []):
                    cur.add((as_["asset"], o["outfit"], r_["code"]))
    except Exception:
        cur = set()
    new_reds = sorted(cur - prev)
    kept = sorted(cur & prev)
    if new_reds:
        ok = False
        blocks.append(("texaudit", f"新增红项 {len(new_reds)}"))
        print(f"[FAIL] texaudit  新增红项 {len(new_reds)}：")
        for t in new_reds:
            print("       " + " / ".join(t))
    else:
        print(f"[PASS] texaudit  既有红项 {len(kept)} 条（记着不阻断）")
    if kept:
        warns.append(("texaudit", f"既有红项 {len(kept)} 条"))

    print("-" * 30)
    if ok:
        print("Asset Gate: PASS" + (f"（{len(warns)} 条告警）" if warns else ""))
        for w in warns:
            print(f"  WARN {w[0]}: {w[1]}")
        return 0
    print("Asset Gate: BLOCKED")
    for b in blocks:
        print(f"  BLOCK {b[0]}: {b[1]}")
    return 1


def cmd_texnormalize(a) -> int:
    """贴图存放/命名收敛：把 22 套服装的贴图目录与文件名压回唯一规则（不开 Blender）。

    唯一规则（docs/901）：`<服装>/生成源（<来源>）/贴图生成（<最小>Kpbr[-<通道><更大>K][-<变体>]）/`
    + `<件>-v<n>_<basecolor|normal|roughness|metallic>.<ext>`。三个动作分开跑：
    `--plan` 只出账、`--apply` 执行并落改名账、`--check` 只判违规（能进闸门）。
    """
    import tex_normalize
    argv = ["--root", str(a.path)]
    for flag in ("plan", "apply", "check"):
        if getattr(a, flag, False):
            argv.append(f"--{flag}")
    if getattr(a, "only", ""):
        argv += ["--only", a.only]
    if getattr(a, "out", None):
        argv += ["--plan-out", str(a.out)]
    return tex_normalize.main(argv)


def cmd_partblender(a) -> int:
    """GSD 审核工作台 P0-b / P2：用本机 Blender 真导入一遍，逐面核对面号，并出六向正交渲染。

    为什么（docs/908）：906 的面号门全在纯 Python 自证；真正被人工拿来看图的是 Blender/第三方 loader。
    它一旦导入时三角化、合并顶点、按 `o` 段重排，面号整体错位，确认就变成确认一份错的图。
    """
    import sys as _sys
    _sys.path.insert(0, str(HERE / "part"))
    import part_blender_check
    argv = [a.path]
    for flag in ("manifest", "reconciled", "render", "out"):
        v = getattr(a, flag, None)
        if v:
            argv += ["--" + flag, str(v)]
    if getattr(a, "sample", None) is not None:
        argv += ["--sample", str(a.sample)]
    if getattr(a, "seed", None) is not None:
        argv += ["--seed", str(a.seed)]
    return part_blender_check.main(argv)


def cmd_partadjudicate(a) -> int:
    """G3.1 人工语义裁决：把一次人工结论按状态机落成新版本，旧版留档、绝不覆盖。

    为什么（docs/909）：只靠 draft/confirmed 两态，审核者发现错分区只能直接改语义，
    历史被抹掉，等于把「曾经确认过一个错方案」的证据销毁。
    """
    import sys as _sys
    _sys.path.insert(0, str(HERE / "part"))
    import part_adjudicate
    argv = []
    if getattr(a, "queue", False):
        argv += ["--queue"]
    if getattr(a, "dry_run", False):
        argv += ["--dry-run"]
    if getattr(a, "decision", None):
        argv += ["--decision", str(a.decision)]
    for flag in ("manifest", "out", "history_dir"):
        v = getattr(a, flag, None)
        if v:
            argv += ["--" + flag.replace("_", "-"), str(v)]
    if getattr(a, "path", None):
        argv.insert(0, str(a.path))
    return part_adjudicate.main(argv)


def cmd_partbinding(a) -> int:
    """G4 硬门禁：绑定计划必须逐条反查到 confirmed region + 完全相等的原始面集 + 同一资产 SHA。

    为什么（docs/909 §五）：「计划里没有 unknown」不等于覆盖完整，也不等于绑对了；
    错绑在渲染里只表现为「某块布跟着错骨头动」，事后极难反查。
    """
    import sys as _sys
    _sys.path.insert(0, str(HERE / "part"))
    import part_binding
    argv = [str(a.path)]
    for flag in ("reconciled", "manifest"):
        v = getattr(a, flag, None)
        if v:
            argv += ["--" + flag, str(v)]
    return part_binding.main(argv)


def cmd_partseg(a) -> int:
    """结构候选切分（不命名）：折角+连通性切块，给人工一个可指着说的边界。

    为什么（docs/911）：蕾娜 z=0 对切被否之后，正确分界不能再用另一个坐标平面去猜；
    折角缝是网格自身的结构事实，块内无 >crease_deg 的折角，边界可以指着说。
    """
    import sys as _sys
    _sys.path.insert(0, str(HERE / "part"))
    import part_seg
    argv = [str(a.path)]
    for flag in ("manifest", "out"):
        v = getattr(a, flag, None)
        if v:
            argv += ["--" + flag, str(v)]
    if getattr(a, "crease", None) is not None:
        argv += ["--crease", str(a.crease)]
    if getattr(a, "min_faces", None) is not None:
        argv += ["--min-faces", str(a.min_faces)]
    return part_seg.main(argv)


def cmd_partmeasure(a) -> int:
    """身体尺寸读数（不命名）：腰围/腿长/脚长的可复算代理量。

    为什么（docs/914）：人工签 region 要用独立物理量纲做旁证——带子多厚、脚多长、
    鞋口高度合不合理。读数只给数，不给 semantics。
    """
    import sys as _sys
    _sys.path.insert(0, str(HERE / "part"))
    import part_measure
    argv = [str(a.path)]
    for flag in ("out",):
        v = getattr(a, flag, None)
        if v:
            argv += ["--" + flag, str(v)]
    if getattr(a, "step", None) is not None:
        argv += ["--step", str(a.step)]
    if getattr(a, "waist_band", None):
        argv += ["--waist-band", a.waist_band]
    if getattr(a, "min_verts", None) is not None:
        argv += ["--min-verts", str(a.min_verts)]
    return part_measure.main(argv)


def cmd_partsymmetry(a) -> int:
    """左右不对称读数：面积 delta + 镜像形状远点占比（不命名、不下语义结论）。

    为什么（docs/917）：AI 生成网格左右不对称是常态，难点在**发现**而不是解释。
    合成夹具定真值（tests/fixtures/symmetry），真实资产只给带级线索。
    """
    import sys as _sys
    _sys.path.insert(0, str(HERE / "part"))
    import part_symmetry
    argv = [str(a.path)]
    if getattr(a, "bands", None):
        argv += ["--bands", a.bands]
    if getattr(a, "flag", None) is not None:
        argv += ["--flag", str(a.flag)]
    if getattr(a, "out", None):
        argv += ["--out", str(a.out)]
    return part_symmetry.main(argv)


def cmd_partsymmissing(a) -> int:
    """镜像缺失候选：把一侧已选面镜像到对侧，产出**待人工审查**的原始面号集合。

    注意：不认领。3.5mm 只是候选对应阈值，结果必须过六视图逐面判定。
    """
    import sys as _sys
    _sys.path.insert(0, str(HERE / "part"))
    import part_sym_missing
    argv = [str(a.path), str(a.override)]
    if getattr(a, "band", None):
        argv += ["--band", a.band]
    if getattr(a, "tol", None) is not None:
        argv += ["--tol", str(a.tol)]
    if getattr(a, "out", None):
        argv += ["--out", str(a.out)]
    return part_sym_missing.main(argv)


def cmd_partaxis(a) -> int:
    """旧 z 轴读数失效闸：只有 axis_audit.status=='VERIFIED' 的记录可被下游消费。

    为什么（docs/913/914）：作废≠删除；文件留档，但旧高度/接地/观察窗读数不得再被引用。
    """
    import sys as _sys
    _sys.path.insert(0, str(HERE / "part"))
    import part_axis
    argv = ["--scan", str(a.path)]
    if getattr(a, "out", None):
        argv += ["--out", str(a.out)]
    return part_axis.main(argv)


def cmd_partreview(a) -> int:
    """GSD 审核工作台 P0/P1：面号保真门 + 只读 proxy（不焊接/不重排/不三角化）。

    为什么（docs/906）：人工签署语义的全部价值压在 `region.source_faces → 原始面号` 上；
    Blender 导入顺序若错一位，确认就变成确认一份错的图。本机无 Blender，先把不依赖它的半段焊死。
    """
    import sys as _sys
    _sys.path.insert(0, str(HERE / "part"))
    import part_review
    argv = [a.path]
    if getattr(a, "reconciled", None):
        argv += ["--reconciled", a.reconciled]
    if getattr(a, "check", False):
        argv += ["--check"]
    if getattr(a, "proxy", None):
        argv += ["--proxy", a.proxy]
    if getattr(a, "audit", False):
        argv += ["--audit"]
    if getattr(a, "sample", None):
        argv += ["--sample", str(a.sample)]
    if getattr(a, "seed", None) is not None:
        argv += ["--seed", str(a.seed)]
    if getattr(a, "out", None):
        argv += ["--out", a.out]
    return part_review.main(argv)


def cmd_partregion(a) -> int:
    """GSD 阶段三：语义区域层（region）与人工裁决合并（只读资产）。

    为什么（docs/905）：壳 ≠ 语义。蕾娜 1 壳有多个语义区，百可花多壳同属一个裙身，
    唯一公共锚点是原始面索引；region 只由人工/视觉裁决产生，几何候选仅作证据。
    """
    import sys as _sys
    _sys.path.insert(0, str(HERE / "part"))
    import part_region
    if getattr(a, "check", False):
        argv = [a.path, "--manifest", a.manifest, "--check"]
    else:
        argv = [a.path, "--overrides", a.overrides]
        if getattr(a, "out", None):
            argv += ["--out", a.out]
    if getattr(a, "candidates", None):
        argv += ["--candidates", a.candidates]
    return part_region.main(argv)


def cmd_partclassify(a) -> int:
    """GSD 阶段二：几何候选规则（只提候选、不写结论，manifest 保持 unknown）。

    为什么单开一层（docs/904）：语义结论必须能被推翻，所以候选落在**独立文件**
    candidates.json，绑 manifest 的 sha；方向性语义（前后/左右/内外）几何层一律不准出。
    """
    import sys as _sys
    _sys.path.insert(0, str(HERE / "part"))
    import part_classify
    if getattr(a, "check", False):
        argv = [a.path, "--check"] + ([a.manifest] if getattr(a, "manifest", None) else [])
    else:
        argv = [a.path] + (["--out", a.out] if getattr(a, "out", None) else [])
    return part_classify.main(argv)


def cmd_partmanifest(a) -> int:
    """GSD 第一阶段面级基线：obj → manifest + G1 覆盖率断言（只读，不改资产，不开 Blender）。

    为什么（2026-12-14，docs/903）：绑定真正的前置不是「怎么拆」，而是
    「每个原始面去了哪里、属于哪个版本」。本命令只回答这个，不做任何语义推断：
    壳体一律 semantic=unknown / confidence=0 / binding_role=null，等识别器来填。
    """
    import sys as _sys
    _sys.path.insert(0, str(HERE / "part"))
    import part_manifest
    argv = [a.path, "--check"] if getattr(a, "check", False) else [a.path]
    if getattr(a, "out", None) and not getattr(a, "check", False):
        argv += ["--out", a.out]
    return part_manifest.main(argv)


def gen_source_of(asset_dir: Path):
    """找一件资产的「可绑定生成源」：生成源目录里的 .obj/.fbx/.glb（排除绑定工作区）。

    为什么要（docs/815）：独角兽两件的 `deliverable_lost` 只说明**绑好的成品丢了**，
    但 `生成源（tripo3d-p2）/贴图生成（4Kpbr）/` 里的 obj + 4 张 4K PBR 还在。
    「成品丢」与「源也丢」是两种局面，前者可以重做，后者只能重新生成。
    """
    if not asset_dir.is_dir():
        return None
    for ext in ("*.obj", "*.fbx", "*.glb"):
        hits = [q for q in asset_dir.rglob(ext)
                if "绑定工作区" not in str(q) and "参考图" not in str(q)]
        if hits:
            return sorted(hits, key=lambda q: -q.stat().st_size)[0]
    return None


_SKILLNUM_SKIP = ("编号迁移", "→ U", "原 S", "历史名", "docs/", "S3GATE", "s3gate", "生成侧")


def skill_num_hits():
    """绑定技能包里是否还残留旧阶段号 S2/S3/S4/S5（docs/816）。

    2026-12-06 编号迁移：`S2 拆件 → U1`、`S3 绑骨 / S4 权重 → U2`、`S5 动作 → U3/U4`。
    迁移后技能包正文仍写过「S3 基准件」「回 S2 查拆件」「进 S5」，读者会以为还有 S3 阶段。
    `S6` 不迁移；带字母的 `S3a/S4a/S4b/S5a/S5b` 是生成侧编号，合法；「生成侧 S3」也合法。
    """
    root = ROOT / ".agents" / "skills" / "rig-binding"
    hits = []
    if not root.is_dir():
        return hits
    for p in sorted(root.rglob("*.md")):
        for no, line in enumerate(p.read_text(encoding="utf-8", errors="replace").split("\n"), 1):
            if any(k in line for k in _SKILLNUM_SKIP):
                continue
            if re.search(r"(?<![A-Za-z0-9_.])S([2-5])(?![A-Za-z0-9_.])", line):
                hits.append((str(p.relative_to(ROOT)), no, line.strip()[:90]))
    return hits


# 账本 conclusion 的「乐观强度」：只分档，不追求刻度精确。
# 用途是判方向（账比屏松 / 一致 / 账比屏紧），不是排序交付质量。
_LEDGER_RANK = {"PASS": 3, "PASS_WITH_LIMITS": 2, "PASS_NO_DEFORM": 1}


def ledger_drift_rows(assets) -> dict:
    """纯函数：账 verdict 与屏 verdict 按乐观强度比前后（可单测，不碰盘）。"""
    rows, up, same, down = [], 0, 0, 0
    for a in assets:
        book = a.get("status") or "—"
        screen = a.get("verdict") or "—"
        d = _LEDGER_RANK.get(book, 0) - _LEDGER_RANK.get(screen, 0)
        up += d > 0
        same += d == 0
        down += d < 0
        rows.append({"asset": a.get("dir"), "book": book, "screen": screen, "delta": d})
    return {"rows": rows, "book_optimistic": up, "same": same, "book_conservative": down,
            "total": len(rows)}


def ledger_drift(root: Path | None = None) -> dict:
    """账本 verdict vs 首屏 verdict 的单向性统计（docs/819）。

    为什么单独量方向：如果只是「偶发不一致」，会双向分布；实测 12/12 全是
    「账比屏乐观、0 一致、0 更保守」——说明账本只会写一次 PASS，之后证据变坏
    也无人回写。这是**单向账本**，不是噪声。
    """
    import status_scan
    tree = status_scan.scan_tree(Path(root or ROOT))
    return ledger_drift_rows(tree.get("assets") or [])


def cmd_ledgerdrift(a) -> int:
    r = ledger_drift()
    print(f"账本 vs 首屏（{r['total']} 件）：账更乐观 {r['book_optimistic']} ｜ 一致 {r['same']} ｜ 账更保守 {r['book_conservative']}")
    bad = [x for x in r["rows"] if x["delta"] > 0]
    for x in sorted(bad, key=lambda y: -y["delta"]):
        print(f"  × {x['asset']}: 账 {x['book']} → 屏 {x['screen']}")
    if bad:
        print("  含义：asset.json 的 verdict 是交付时的一次性断言，证据变坏后没有回写路径。")
    return 1 if bad else 0


def skill_xref_report(root: Path | None = None) -> dict:
    """技能卡（预期流程）↔ 执行层（真实能力）的机械对账（docs/818）。

    三查，都是「文档说了、代码没有」的类型：
      ① 卡里 `run.py <子命令>` 是否真有这个 parser；
      ② status_scan._verdict 产出的判词，s6-verify.md 是否收录；
      ③ 卡里写的 `checks.<名>` 是否有 manifest 的 `--<名>` 生产者（没有＝跑完不落账）。
    另加一条结构位：deliver 链里有没有拆件闸。只报，不改判。
    """
    import re
    root = Path(root or ROOT)
    sk = root / ".agents" / "skills" / "rig-binding"
    md = [sk / "SKILL.md"] + sorted((sk / "references").glob("*.md"))
    text = "\n".join(p.read_text(encoding="utf-8") for p in md if p.exists())

    # 子命令表走 subcommands.py（2026-12-11，D-04）：这里此前自带一份正则，
    # 与 toollint 那份写法不同（这份漏 add_parser 前不是 sub. 的写法），同一件事两种读法。
    import subcommands
    subs = set(subcommands.names(HERE / "run.py"))
    used = set(re.findall(r"run\.py\s+([a-z][a-z0-9_-]*)", text))
    cmd_missing = sorted(s for s in used if s not in subs)

    st = (HERE / "status_scan.py").read_text(encoding="utf-8")
    i = st.find("def _verdict(")
    j = st.find("\ndef ", i + 5)
    verdicts = set(re.findall(r'return "([A-Z][A-Z0-9_]+)"', st[i:j]))
    s6 = sk / "references" / "s6-verify.md"
    s6t = s6.read_text(encoding="utf-8") if s6.exists() else ""
    verdict_missing = sorted(v for v in verdicts if v not in s6t)

    evid = set(re.findall(r"checks\.([a-z][a-z0-9_]+)", text))
    mf = (HERE / "manifest.py").read_text(encoding="utf-8")
    prod = set(re.findall(r'add_argument\("--([a-z0-9_-]+)"', mf))
    # 2026-12-11：生产者判据补「代码里真的写了 out["<k>"]」，不再只认同名 CLI 旗标。
    # 反例：checks.deform_probe 由 manifest.py `out["deform_probe"] = {` 写入，旗标却叫 --probe-*，
    # 旧判据把真生产者判成"无"，SKILL 因此长期挂着一条假落差（skillxref ③）。
    prod |= {k.replace("_", "-") for k in re.findall(r'out\["([a-z0-9_]+)"\]\s*=', mf)}
    evid_missing = sorted(e for e in evid if e.replace("_", "-") not in prod)

    # U1 四件事：哪些结果能进账。判据是「读数有没有真的写进某个 checks 域」，
    # 不是「manifest 里有没有同名参数」——rigfit 就栽在这条字面判定上：它没有
    # `--rigfit`，但 s3gate ④ 段把六行判定直搬进 checks.s3gate.checks，再经
    # `--s3gate` 进账（真读数由 test_ledger_reach.py 端到端验）。
    s3src = (HERE / "s3gate.py").read_text(encoding="utf-8")
    _reach = {
        "rigfit": "checks.s3gate" if "rigfit.fit(" in s3src else None,
        "splitgate": "manifest --split" if ("splitgate" in prod or "split" in prod) else None,
        # 只在 relink 链上当闸（rc=2 拦导出），不进 asset.json；按卡里是否要求 --json 落账判
        "texprobe": ("tex_probe --json" if re.search(r"texprobe[^\n]*--json", text) else None),
    }
    ledger_gaps = [c for c, v in _reach.items() if v is None]
    # ④ 阶段表里写了的子命令，卡里必须提到（2026-12-07 加：G6/G7 加了、`views` 成了
    # 流程默认动作，卡里却都没有 → 用户照卡做就漏掉半条流程）。
    # S1 属生成侧（3d-asset-pipeline），本卡不覆盖，豁免。
    from rigcheck_util import BIND_STAGES
    stage_cmd_missing = sorted({c for s2 in BIND_STAGES if s2["id"] != "S1"
                                for c in s2["cmds"] if c not in text})
    roles = [c.get("role") for c in DELIVER_CHAIN]
    deliver_gaps = [] if "split" in roles else ["deliver 链 = %s，不含拆件闸：U1 第 3 步 FAIL 也照交" % "/".join(roles)]

    return {"cmd_missing": cmd_missing, "verdict_missing": verdict_missing,
            "evidence_without_producer": evid_missing, "deliver_gaps": deliver_gaps,
            "ledger_gaps": ledger_gaps, "ledger_reach": _reach,
            "ok": not (cmd_missing or verdict_missing or evid_missing or deliver_gaps
                       or stage_cmd_missing or ledger_gaps)}


def cmd_skillxref(a) -> int:
    r = skill_xref_report()
    print("技能卡↔执行层对账（rig-binding）")
    print(f"  ① 卡里引用但 parser 没有的子命令：{r['cmd_missing'] or '无'}")
    print(f"  ② status 会产但 s6-verify 未收录的判词：{r['verdict_missing'] or '无'}")
    print(f"  ③ 卡里写了 checks.<名> 但 manifest 无生产者的：{r['evidence_without_producer'] or '无'}")
    _viareach = [f"{k}→{v}" for k, v in (r.get("ledger_reach") or {}).items() if v]
    if _viareach:
        print(f"   U1 已接的：{'，'.join(_viareach)}")
    if r["ledger_gaps"]:
        print(f"   U1 跑完无处落账：{'/'.join(r['ledger_gaps'])}")
    for g in r["deliver_gaps"]:
        print(f"  ④ {g}")
    if r.get("stage_cmd_missing"):
        print(f"  ⑤ 阶段表有、卡里没提的子命令：{r['stage_cmd_missing']}")
    print("  结论：", "一致" if r["ok"] else "有落差（上面逐条）")
    return 0 if r["ok"] else 1


def cmd_criteria(a) -> int:
    """判据外置层：`run.py criteria show|check|eval|delta …`。

    2026-12-12 对照 hello-3dneko：判据写死在 if 链里 → 不能按件标定。
    这里把阈值搬进 criteria/*.json，保留 unit / limit / excess / penalty 与指纹。
    """
    import criteria
    return criteria.main(list(a.rest))


def cmd_dojo(a) -> int:
    """资产修模练习场（对标 hello-3dneko 的 dojo）：`run.py dojo setup|grade --…`。

    分数不是另起一套口径：缺陷清除/保留/浮岛/干净/证据五项都复用本仓既有判法
    （面心匹配、shell 连通、退化面），第⑤项要求自报读数与复算一致——防「嘴上修了」。
    """
    import dojo
    return dojo.main(list(a.rest))


def cmd_stages(a) -> int:
    """绑定阶段单源（docs/817）：`run.py stages` 打印，`--check` 校验各处表述与它一致。"""
    from rigcheck_util import BIND_STAGES, BIND_STAGE_NAMES
    if not a.check:
        for s in BIND_STAGES:
            print(f"{s['name']:<14} 入口：{s['entry']}")
            print(f"{'':<14} 命令：{' / '.join(s['cmds'])}")
            print(f"{'':<14} 判词：{s['verdict']}")
            print(f"{'':<14} 回退：{s['exit']}")
        print(f"\n共 {len(BIND_STAGES)} 个阶段（唯一来源：_rigcheck/rigcheck_util.py BIND_STAGES）")
        return 0
    bad = []
    for rel in (".agents/skills/rig-binding/SKILL.md",
                "docs/792-bind_pipeline_sop_2026-12-06.md"):
        p = ROOT / rel
        if not p.exists():
            continue
        text = p.read_text(encoding="utf-8")
        for name in BIND_STAGE_NAMES:
            if name not in text:
                bad.append(f"{rel}: 缺阶段「{name}」")
    for f, no, txt in skill_num_hits():
        bad.append(f"{f}:{no}: 旧阶段号 {txt[:40]}")
    for b in bad:
        print(f"  × {b}")
    print(f"stages：{'一致' if not bad else f'{len(bad)} 处不一致'}")
    # 同上：不一致是「有违规」= 1，不是「没判成」。
    return 1 if bad else 0


def cmd_skillnum(a) -> int:
    hits = skill_num_hits()
    for f, no, txt in hits:
        print(f"  × {f}:{no}  {txt}")
    if hits:
        print(f"skillnum：{len(hits)} 处旧绑定阶段号（应写 U1/U2/U3/U4；S6 与 S4a/S4b/S5a/S5b 例外）")
    else:
        print("skillnum：0 处旧绑定阶段号")
    # 口径：1 = 有违规（这里就是有残留），2 = 没判成。此前这里返回 2，
    # 与 gate_rc 单一事实源冲突（`rc-wording` 规则把这个语病记了 2 处存量）。
    return 1 if (hits and getattr(a, "strict", False) is True) else 0


def cmd_relink(a) -> int:
    """账 vs 盘一致性：`asset.json` 指向的 .glb 不在盘上时，报它能不能从 .blend 重导。

    背景（docs/806）：14 个资产里 12 个的账指向的 GLB 本机不存在，GLB 从未进过 git。
    但 `.blend` 大多在——所以「缺 GLB」不等于「不能复核」，可以现场重导。

    报和动是两件事：不给 `--write` 只列表（恒 0）；给了才逐条重导，
    并且**不自动改 asset.json**——新 sha 打出来，由人决定要不要更新账。
    """
    dist = ROOT / "rigcheck-dist"
    if not dist.exists():
        _die(f"找不到 {dist}")
    if getattr(a, "stamp", None) is True:
        return cmd_relink_stamp(a)
    rows, bad = [], 0
    for aj in sorted(dist.glob("*/asset.json")):
        try:
            d = json.loads(aj.read_text(encoding="utf-8"))
        except Exception as e:
            rows.append((aj.parent.name, "-", "账读不出", str(e)[:40]))
            bad += 1
            continue
        fs = d.get("files") or {}
        pairs = [("主", fs.get("blend"), fs.get("glb"))]
        for k, v in (fs.get("outfits") or {}).items():
            pairs.append((k, (v or {}).get("blend"), (v or {}).get("glb")))
        for tag, b, g in pairs:
            if not g or (dist / g).exists():
                continue
            # 素材台账（bind="-"）：只有参考图与生成源记录，从来没有绑定件，不参与重导判定
            if str(d.get("bind")) in ("-", "na"):
                rows.append((aj.parent.name, tag, "素材台账（无绑定件）", str(g)[-36:], g, b))
                continue
            # 成品已丢失（deliverable_lost）：账里主动登记过「件不在了」，不是新缺陷
            if fs.get("deliverable_lost"):
                src = gen_source_of(ROOT / "rigcheck-assets" / aj.parent.name)
                if src is not None:
                    st = f"成品丢·源在（可重做 {src.name} {src.stat().st_size / 1e6:.1f}MB）"
                else:
                    st = "成品丢·源也无"
                rows.append((aj.parent.name, tag, st, str(fs["deliverable_lost"]), g, b))
                continue
            bp = dist / b if b else None
            ok = bool(bp and bp.exists())
            rows.append((aj.parent.name, tag, "可重导" if ok else "无源（blend 也缺）",
                         str(bp) if ok else Path(g).name, g, b))
            bad += 0 if ok else 1
    if not rows:
        print("relink：账与盘一致（asset.json 指向的 glb 全在）")
        return 0
    print(f"{'资产':<22}{'服装':<8}{'状态':<18}源/缺件")
    for name, tag, st, x, _g, _b in rows:
        print(f"{name:<22}{tag:<8}{st:<18}{x}")
    n_ok = sum(1 for r in rows if r[2] == "可重导")
    n_mat = sum(1 for r in rows if r[2].startswith("素材"))
    n_lost = sum(1 for r in rows if r[2].startswith("成品丢"))
    n_src = len(rows) - n_ok - n_mat - n_lost
    n_src_ok = sum(1 for r in rows if "源在" in r[2])
    n_src_no = sum(1 for r in rows if "源也无" in r[2])
    print(f"\n共 {len(rows)} 处 glb 不在盘：可重导 {n_ok} / 素材台账 {n_mat} / "
          f"已丢失 {n_lost}（源在可重做 {n_src_ok} · 源也无 {n_src_no}） / 无源 {n_src}")
    if a.write:
        outdir = Path(a.out_dir)
        if a.inplace:
            print("— 三段链：texlink → texprobe → glb_export，产物直接落账里指的真实路径（不改账）—")
        else:
            print(f"— 三段链：texlink → texprobe → glb_export，产物落 {outdir}（不动资产、不改账）—")
        done, skip = 0, 0
        for name, tag, st, src, grel, _brel in rows:
            if st != "可重导":
                continue
            blend = Path(src)
            if a.inplace:
                glbout = dist / grel
                glbout.parent.mkdir(parents=True, exist_ok=True)
                texblend = Path(tempfile.mkdtemp(prefix="relink_")) / f"{blend.stem}_tex.blend"
            else:
                d = outdir / f"{name}-{tag}"
                d.mkdir(parents=True, exist_ok=True)
                texblend = d / f"{blend.stem}_tex.blend"
                glbout = d / f"{blend.stem}.glb"
            print(f"· {name} / {tag}")
            pick, targs = texlink_plan(blend)
            if pick is None:
                print("  · 无贴图包（纯色件），跳过 texlink")
                texblend = blend
            else:
                print(f"  texlink ← {pick['name']}")
                r = run_blender("tex_link.py", ["--out", str(texblend)] + targs,
                                blend=blend, label=f"texlink:{name}")
                if r.returncode != 0:
                    print(f"  × texlink 失败 rc={r.returncode}")
                    skip += 1
                    continue
            tp = run_blender("tex_probe.py", [], blend=Path(texblend), label=f"tex:{name}")
            if tp.returncode != 0:
                print("  × 贴图仍 MISSING，跳过导出（否则白模 GLB，docs/808）")
                skip += 1
                continue
            if glbout.exists():
                glbout.unlink()          # glb_export.py 没有 --force，先清旧产物
            r = run_blender(_script("glb_export"), [str(glbout)],
                            blend=Path(texblend), label=f"glb:{name}")
            if r.returncode != 0:
                print(f"  × 导出失败 rc={r.returncode}")
                skip += 1
                continue
            size = glbout.stat().st_size / 1e6 if glbout.exists() else 0
            import hashlib as _hl
            sha = _hl.sha256(glbout.read_bytes()).hexdigest()[:16] if glbout.exists() else "-"
            print(f"  ✓ {glbout.name}  {size:.1f}MB  sha={sha}")
            done += 1
        print(f"\n完成 {done} / 跳过 {skip}")
    return 1 if (a.strict and bad) else 0


def cmd_relink_stamp(a) -> int:
    """用盘上现有的 GLB 更新账里的 `glb_sha / glb_mb / sha_src / sha_stamped`。

    为什么和 relink 分开：`relink --write` 是「造文件」，`--stamp` 是「认文件」。
    落盘以后账里的 sha 一定过期（重导出来的字节不可能和旧账一致），这时需要一次
    「以盘为准」的重写，且必须留证据（`sha_src=relink` + 时间戳），不能被当成
    从来没变过。
    """
    import datetime
    import hashlib
    dist = ROOT / "rigcheck-dist"
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    same, diff, miss = 0, 0, 0
    for aj in sorted(dist.glob("*/asset.json")):
        try:
            d = json.loads(aj.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            print(f"  ! {aj.parent.name} 账读不出：{str(e)[:50]}")
            continue
        fs = d.get("files") or {}
        targets = [(fs, "主")]
        for k, v in (fs.get("outfits") or {}).items():
            targets.append((v or {}, k))
        changed = False
        for blk, tag in targets:
            g = blk.get("glb")
            if not g:
                continue
            p = dist / g
            if not p.exists():
                miss += 1
                continue
            sha = sha256_of(p)
            mb = round(p.stat().st_size / 1e6, 1)
            if blk.get("glb_sha") == sha and blk.get("glb_mb") == mb:
                same += 1
                continue
            diff += 1
            print(f"  ≠ {aj.parent.name} / {tag:<6} {mb:>6.1f}MB  {sha[:12]}")
            if a.stamp:
                blk["glb_sha"] = sha
                blk["glb_mb"] = mb
                blk["sha_src"] = "relink"
                blk["sha_stamped"] = now
                changed = True
        if a.stamp and changed:
            aj.with_suffix(".json.bak").write_text(aj.read_text(encoding="utf-8"), encoding="utf-8")
            aj.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"\n一致 {same} / 待更新 {diff} / 盘上无文件 {miss}")
    if not a.stamp:
        print("（只报。加 --stamp 才写回账，写前备份 asset.json.bak）")
    return 0


def cmd_exportassert(a) -> int:
    """导出前断言（glTF 只有 LBS + JOINTS_0/WEIGHTS_0 VEC4）：视口好看 ≠ 引擎达标。

    A1 每顶点影响 ≤4（mobile ≤2）；A2 不得开 Preserve Volume；A3 手部件单骨刚性 + 袖口不跨 >2 骨；
    A4 肢体链骨长 ≤0.35H（抓「一根骨横跨整条手臂」这类嫁接错位）。
    退出码：0 = OK；1 = FAIL；2 = 用法/崩溃。
    """
    path = Path(a.blend)
    if not path.exists():
        print(f"用法错误：找不到 {path}", file=sys.stderr)
        return 2
    argv = ["--tier", a.tier]
    if a.waiver: argv += ["--waiver", a.waiver]
    if a.reason: argv += ["--reason", a.reason]
    if a.trigger: argv += ["--trigger", a.trigger]
    p = run_blender(_script("export_assert"), argv, blend=str(path),
                    keep=("A0", "A1", "A2", "A3", "A4", "NOTE", "WAIVED", "WAIVER", "VERDICT", "FAIL"),
                    verbose=a.verbose)
    return min(p.returncode, 2)


def cmd_limbprobe(a) -> int:
    """肢体件特写探针（docs/1022）：只动一根骨、只框这段、出静息/摆后/差异三联图。

    「绑脚却只看得到全身」「转 35° 其实 0.05mm」这类假通过，靠它当场暴露：
    控制骨空转自动降级到形变骨直摆，并列出本腿之外被带动的骨。
    """
    argv = ["--bone", a.bone, "--deg", str(a.deg), "--axis", a.axis]
    if a.outdir:
        argv += ["--outdir", a.outdir]
    if a.tag:
        argv += ["--tag", a.tag]
    if a.no_pair:
        argv += ["--pair", "0"]
    path = Path(a.path)
    if not path.exists():
        print(f"用法错误：找不到 {path}", file=sys.stderr)
        return 2
    p = run_blender(_script("limb_probe"), argv, blend=str(path),
                    keep=("RESOLVE", "BONE", "MODE", "RAW", "DISP", "CONTAM", "DIFF", "SAVE", "JSON", "判词"),
                    verbose=a.verbose)
    if p.returncode == 0 and a.outdir:
        panels = sorted(Path(a.outdir).glob((a.tag or "*") + "_panel_*.png"))
        for pn in panels:
            annotate_cells(pn, [("静息", 0.0, 1 / 3), ("摆后", 1 / 3, 2 / 3), ("差异（热区）", 2 / 3, 1.0)],
                           note=f"{a.bone} · {a.axis} {a.deg:+.1f}° · {pn.parent.name}")
    return min(p.returncode, 2)


def cmd_eyediag(a) -> int:
    """眼部闭合件诊断（docs/842）：件到头壳有符号深度 + 骨通道实测位移 + 标注图。

    只出读数，不出「好不好看」：深度 mm 与位移 px 都是量；观感走人工三态（docs/1007）。
    退出码：0 = 无 FAIL 项；1 = 有 FAIL（如 BONE_CHANNEL_DEAD）；2 = 用法错误/没跑成。
    """
    if a.selftest:
        p = run_py("eyediag_draw", ["--selftest"], verbose=a.verbose)
        return min(p.returncode, 2)
    if not a.blend:
        print("用法错误：eyediag 需要 --blend（--selftest 除外）", file=sys.stderr)
        return 2
    blend = Path(a.blend)
    if not blend.is_file():
        print(f"用法错误：找不到 {blend}", file=sys.stderr)
        return 2
    out = Path(a.out) if a.out else blend.with_suffix(".eyediag.json")
    shot = None
    argv = ["--out", str(out)]
    if a.sheet:
        shot = Path(a.sheet).with_name(Path(a.sheet).stem + ".parts.png")
        argv += ["--shot", str(shot)]
    for k, v in (("head", a.head), ("parts", a.parts), ("armature", a.armature),
                 ("ortho", a.ortho), ("res", a.res), ("z", a.z), ("pose-deg", a.pose_deg),
                 ("shift-mm", a.shift_mm)):
        if v not in (None, ""):
            argv += ["--" + k, str(v)]
    if a.sweep:                       # 负数开头的值必须写成 --k=v，否则 argparse 当成选项
        argv.append(f"--sweep={a.sweep}")
    p = run_blender(_script("eyediag"), argv, blend=str(blend), verbose=a.verbose)
    if p.returncode >= 2 or not out.exists():
        print(f"× eyediag 未产出读数（rc={p.returncode}，{out} 缺失）", file=sys.stderr)
        return 2
    if a.sheet:
        stem = Path(shot).stem
        base = Path(shot).with_name((stem[:-6] if stem.endswith(".parts") else stem) + ".base.png")
        if base.is_file():
            c = run_py("eyediag_cover", ["--json", str(out), "--base", str(base), "--parts", str(shot)],
                       verbose=a.verbose)
            if c.returncode:
                return min(c.returncode, 2)
        q = run_py("eyediag_draw", ["--json", str(out), "--shot", str(base), "--out", str(a.sheet)],
                   verbose=a.verbose)
        if q.returncode:
            return min(q.returncode, 2)
    return 0 if p.returncode == 0 else 1


def cmd_splitgate(a) -> int:
    """拆分形态门禁（docs/1018）：绑定件与成品都必须是部件拆分形态。

    与 `split`（读数：SPLIT_OK/PARTIAL/MONOLITH，只报不拦）和 `multipart`（既成 GLB
    的逐件贴图审计）分工：本命令是**门**，六条判据任一 ERROR 即非零退出，可挂流水线。
    """
    argv = []
    if a.strict:
        argv.append("--strict")
    if a.out:
        argv += ["--out", a.out]
    path = Path(a.path)
    if not path.exists():
        print(f"用法错误：找不到 {path}", file=sys.stderr)
        return 2
    if path.suffix.lower() == ".blend":
        p = run_blender(_script("split_gate"), argv, blend=str(path),
                        keep=("门禁", "G1", "G2", "G3", "G4", "G5", "G6", "判词", "件数"), verbose=a.verbose)
        return min(p.returncode, 2)
    if path.suffix.lower() == ".glb":
        from split import split_gate as sg
        r = sg.probe_glb(str(path), strict=a.strict)
        s = r["stats"]
        print(f"== 拆分形态门禁 {r['file']} (rev {sg.SPLIT_GATE_REV}) ==")
        _uv = s.get("uv") or {}
        print(f"  件数={s['parts']} 材质={s['materials']}(记账) "
              f"{'UV重叠=' + str(_uv.get('overlap_cells')) if _uv.get('cells') and _uv.get('parts_with_uv', 0) >= 2 else 'UV=SKIP'} "
              f"最大件顶点={s['max_vert_share']:.0%}"
              f" 最大件面数={s['max_tri_share']:.0%} 无绑定={s['unbound']}")
        for c in r["codes"]:
            print(f"  [{c['level']}] {c['code']} {c['msg']}")
        print(f"  判词: {r['verdict']}")
        if a.out:
            Path(a.out).parent.mkdir(parents=True, exist_ok=True)
            Path(a.out).write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"  → 读数 {a.out}")
        return 0 if r["ok"] else 1
    print(f"用法错误：splitgate 只接受 .blend / .glb，收到 {path}", file=sys.stderr)
    return 2


def cmd_section(a) -> int:
    """横切面对比（ADR §二十.15）：两版各切一刀，拼成一张带标签的对照图。

    为什么是「切」而不是「拍全身」：撕裂发生在**一圈接缝**上，全身照里那圈要么被别的件挡住、
    要么只有几个像素；把它沿水平面切开从上往下拍，坏的地方直接飞出一圈尖刺，一眼就能看出量级。
    """
    from pathlib import Path as _P
    out = _P(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.parent / ".sect_tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    p1, p2 = tmp / "a.png", tmp / "b.png"
    base = ["--part", a.part, "--z", str(a.z), "--scale", str(a.scale), "--px", str(a.px)]
    if getattr(a, "hot", False):
        base += ["--hot", "--hot-thr", str(a.hot_thr)]
    if a.bone:
        base += ["--bone", a.bone, "--deg", str(a.deg)]
    for blend, png, extra in ((a.a, p1, []), (a.b, p2, (["--collapse"] if a.collapse_b else []))):
        r = in_blender(str(blend), _script("section_compare"), base + ["--out", str(png)] + extra,
                       verbose=a.verbose)
        if r.returncode != 0 or not png.exists():
            print("section 失败：%s（rc=%s）" % (blend, r.returncode), file=sys.stderr)
            return 2
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception:                                        # 没装 PIL 就只留两张原图
        print("section 无 PIL，输出：%s %s" % (p1, p2))
        return 0
    A, B = Image.open(str(p1)).convert("RGB"), Image.open(str(p2)).convert("RGB")
    w, h = A.size
    canvas = Image.new("RGB", (w * 2 + 12, h + 34), (255, 255, 255))
    canvas.paste(A, (0, 34))
    canvas.paste(B, (w + 12, 34))
    d = ImageDraw.Draw(canvas)
    font = None
    # 标签是中文时 DejaVu 会画成方框；优先 CJK 字体（Noto CJK 是 ttc，PIL 支持 index=0）
    for fp in ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
               "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
               "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        if _P(fp).exists():
            from PIL import ImageFont as _IF
            font = _IF.truetype(fp, 16)
            break
    if font is None:
        from PIL import ImageFont as _IF
        font = _IF.load_default()
    d.text((8, 8), a.label_a, fill=(150, 0, 0), font=font)
    d.text((w + 20, 8), a.label_b, fill=(0, 110, 40), font=font)
    canvas.save(str(out))
    print("SECTION -> %s（刀面 z=%.3f，件 %s，骨 %s %+.0f°）"
          % (out, a.z, a.part, a.bone or "-", a.deg))
    return 0


def _compose_gate_matrix(a) -> None:
    """闸门判红时只出了格子（Blender 无 PIL），拼图在这儿做（ADR §二十.21）。

    读闸门 JSON 里的 `g6t.auto_section_matrix_cells / section_matrix_rows`，
    拼成一张 `<json>_matrix.png`；任何一步缺失就安静跳过，绝不影响判词。
    """
    from pathlib import Path
    jp = Path(str(getattr(a, "json", "") or ""))
    if not jp.is_file():
        return
    try:
        doc = json.loads(jp.read_text(encoding="utf-8"))
        g = doc.get("g6t") or {}
        cells = str(g.get("auto_section_matrix_cells") or "")
        rows = g.get("section_matrix_rows") or []
        if not cells or not rows:
            return
        cdir = Path(cells)
        if not cdir.is_absolute():
            cdir = ROOT / cdir
        import sect_grid
        tup = [(r["tag"], r["bone"], float(r["deg"]), 0.0, float(r["p999"]), 0.0, 0,
                str(cdir / (r["tag"] + ".png"))) for r in rows]
        out = str(jp.with_suffix("")) + "_matrix.png"
        sect_grid.compose_grid(tup, out, "%s × %s：判红自动矩阵（每格=该角度切片；右下角 p99.9）"
                               % (g["worst"]["part"], g["worst"]["bone"]))
        g["auto_section_matrix"] = out
        jp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        print("GATE  matrix %s" % out)
    except Exception as e:
        print("GATE  note matrix 拼图跳过：%s" % e)


def cmd_bindgate(a) -> int:
    """绑定闸门（docs/1003 §十六之十七之四）：判「变形到底存不存在」，不是「变形好不好看」。

    G1 最大件占比 / G2 heat 覆盖 / G3 探针骨动没动 / G4 单骨吞权重（只 WARN）。
    FAIL 退出码 1——上游 `bind_flow` 段 3.5 直接把它当基线准入。
    """
    blend = Path(a.blend)
    if not blend.exists():
        print(f"用法错误：找不到 {blend}", file=sys.stderr)
        return 2
    argv = ["--quiet"]
    if a.json:
        argv += ["--json", a.json]
    for k, v in (("max-share", a.max_share), ("min-cov", a.min_cov),
                 ("min-move-mm", a.min_move_mm), ("min-moved-verts", a.min_moved_verts),
                 ("max-owner", a.max_owner), ("probe-bones", a.probe_bones),
                 ("clip-check", a.clip_check), ("clip-pick", a.clip_pick),
                 ("clip-step", a.clip_step), ("clip-max", a.clip_max),
                 ("clip-dead", a.clip_dead), ("deform-model", a.deform_model)):
        if v is not None:
            argv += ["--" + k, str(v)]
    if getattr(a, "union", None):
        argv += ["--union", str(a.union)]
    if getattr(a, "probe_empty", None):
        argv += ["--probe-empty", str(a.probe_empty)]
    if getattr(a, "torso_classes", None):
        argv += ["--torso-classes", str(a.torso_classes)]
    if getattr(a, "torso_skin", None):
        argv += ["--torso-skin", str(a.torso_skin)]
    if getattr(a, "no_section", False):
        argv += ["--no-section"]
    if getattr(a, "section_matrix", None) is not None:
        argv += ["--section-matrix", str(a.section_matrix)]
    if getattr(a, "hair_arm_exempt", None):
        argv += ["--hair-arm-exempt", str(a.hair_arm_exempt)]
    p = in_blender(str(blend), _script("bind_gate"), argv, verbose=a.verbose)
    _compose_gate_matrix(a)
    reg = getattr(a, "register", None)
    if reg and p.returncode not in (0, 1):
        # 静默跳过 = 下一轮以为「登记过」；rc 不是 PASS/FAIL 就明说没落账
        print("REGISTER_REFUSE %s：bindgate rc=%s（不是 0/1 读数，不落账）"
              % (reg, p.returncode), file=sys.stderr)
    elif reg and not a.json:
        print("REGISTER_REFUSE %s：缺 --json（证据必须留读数文件，否则无从复核）"
              % reg, file=sys.stderr)
    elif reg and not Path(a.json).is_file():
        print("REGISTER_REFUSE %s：读数文件没生成 %s" % (reg, a.json), file=sys.stderr)
    elif reg:
        try:
            doc = json.loads(Path(a.json).read_text(encoding="utf-8"))
            ap = Path(a.register)
            asset = json.loads(ap.read_text(encoding="utf-8"))
            primary = (asset.get("files") or {}).get("blend")
            match = False
            if primary:
                for cand in (ROOT / primary, ROOT / "rigcheck-dist" / primary):
                    if cand.exists() and cand.resolve() == blend.resolve():
                        match = True
                        break
            if primary and not match:
                # 一件资产账只登记主件；拿副件读数覆盖会把 U3 准入换成另一件的身子
                print("REGISTER_REFUSE %s：账主件是 %s，本次是 %s（副件不落主账）"
                      % (ap, primary, repo_rel(blend)))
                return min(p.returncode, 2)
            rep = repo_rel(a.json)
            if not is_reports_under(rep, "bindgate"):
                # 只拒「仓外」不够：仓库内散落在 docs/、assets/ 下的 json 也会被静默收账。
                # 证据必须住在统一落点，下一轮才知道去哪儿复核。
                print("REGISTER_REFUSE %s：读数 %s 不在 _rigcheck/reports/bindgate/ 下（%s）"
                      % (ap, rep, "仓外临时盘易失效" if os.path.isabs(rep) else "证据须落统一目录"))
                return min(p.returncode, 2)
            failed = [k.upper() for k in ("g1", "g2", "g3", "g4", "g5", "g6", "g7", "g8")
                      if str((doc.get(k) or {}).get("verdict", "")).upper().startswith("FAIL")]
            asset.setdefault("checks", {})["bindgate"] = {
                "rev": doc.get("rev"), "verdict": doc.get("verdict"),
                "failed": failed,          # 报告被清理后仍能读出「哪几条红」
                "motion_smoke": doc.get("motion_smoke") or {},
                "report": rep,
                "blend": repo_rel(blend),
                "blend_sha": sha256_of(blend, short=12),
            }
            from rigcheck_util import atomic_write_text
            atomic_write_text(ap, json.dumps(asset, ensure_ascii=False, indent=1))
            m = (doc.get("motion_smoke") or {})
            print("REGISTER bindgate -> %s（motion_smoke ran=%s G6=%s G8=%s）"
                  % (ap, m.get("ran"), m.get("g6"), m.get("g8")))
        except Exception as e:
            print("REGISTER_FAIL %s: %s" % (a.register, e), file=sys.stderr)
    return min(p.returncode, 2)


def cmd_repose(a) -> int:
    """姿态重生：A 类只拉直骨架（网格/权重哈希断言不变），B 类拿无动作 T 件重绑（docs/1003）。"""
    rig = Path(a.rig).resolve()
    if not rig.is_file():
        print(f"用法错误：找不到权重源 {rig}", file=sys.stderr)
        return 2
    out = Path(a.out).resolve()
    argv = ["--rig", str(rig), "--out", str(out)]
    if a.t_obj:
        t = Path(a.t_obj).resolve()
        if not t.is_file():
            print(f"用法错误：找不到 T 姿件 {t}", file=sys.stderr)
            return 2
        argv += ["--t-obj", str(t)]
    if a.rot:
        argv += ["--rot", a.rot]
    if a.trim_mm is not None:
        argv += ["--trim-mm", str(a.trim_mm)]
    if a.no_blend:
        argv.append("--no-blend")
    if a.no_straighten:
        argv.append("--no-straighten")
    if a.force:
        argv.append("--force")
    p = run_blender(_script("repose"), argv)
    return min(p.returncode, 2)


def cmd_views(a) -> int:
    """视觉联审：一条命令出「姿态矩阵 × 视角 × 热力」的对照表（docs/1003 §十六之十七之五）；
    `--preset tpose` 出真 T 姿两视（原 papers/tpose_shot.py，12-07 并入）。"""
    blend = Path(a.blend)
    if not blend.exists():
        print(f"用法错误：找不到 {blend}", file=sys.stderr)
        return 2
    argv = ["--outdir", a.outdir, "--tag", a.tag, "--preset", a.preset,
            "--views", a.views, "--res", a.res]
    if a.heat:
        argv += ["--heat", "--heat-max", str(a.heat_max),
                 "--heat-mode", a.heat_mode, "--gate-mm", str(a.gate_mm)]
    if getattr(a, "states", None):
        argv += ["--states", a.states]
    if getattr(a, "bones", None):
        argv += ["--bones", a.bones]
    if getattr(a, "xray", False):
        argv += ["--xray", "--xray-alpha", str(a.xray_alpha)]
    if a.no_sheet:
        argv.append("--no-sheet")
    if getattr(a, "isolate", None):
        argv += ["--isolate", a.isolate]
    if getattr(a, "isolate_bone", None):
        argv += ["--isolate-bone", a.isolate_bone]
    if getattr(a, "weight_bones", None):
        argv += ["--weight-bones", a.weight_bones]
    if getattr(a, "cross_mask", None):
        argv += ["--cross-mask", a.cross_mask]
    if getattr(a, "margin", None):
        argv += ["--margin", str(a.margin)]
    p = in_blender(str(blend), _script("bind_views"), argv, verbose=a.verbose)
    return min(p.returncode, 2)


def cmd_retarget(a) -> int:
    """把「被外链骨吃掉」的权重按距离场改派回指定骨链（不回退为删除：删除会造 neutral_bone 端面）。

    修的是实测问题：Tripo 把头发件 74.5% 顶点接到四肢骨（抬臂整束头发跟着飞）。
    实测莲：改派到 Head → 发件超线 935 → 0；改派到 NeckTwist01 反而 935 → 1564
    （扭骨绕轴转会把挂上去的顶点甩开）——所以目标骨里的扭骨默认剔除。
    """
    blend = Path(a.blend)
    if not blend.exists():
        print(f"用法错误：找不到 {blend}", file=sys.stderr)
        return 2
    argv = ["--parts", a.parts, "--from", a.from_re, "--to", a.to,
            "--power", str(a.power), "--top", str(a.top)]
    if a.out:
        argv += ["--save", a.out]
    if a.report:
        argv += ["--report", a.report]
    if a.dry_run:
        argv.append("--dry-run")
    if a.allow_twist:
        argv.append("--allow-twist")
    p = in_blender(str(blend), _script("part_retarget"), argv, verbose=a.verbose)
    return min(p.returncode, 2)


def cmd_partsplit(a) -> int:
    """按连通壳拆部件件（docs/1003）：整模 → N 件，权重/UV/材质/父子照搬。

    `--hair-bone` 把拆出来的长发整体收到一根骨上（先修「头发跟腿走」，
    要摆动另建骨链；热权重给的 `DEF-thigh` 主导不改就一直在）。
    """
    blend = Path(a.blend)
    if not blend.exists():
        print(f"用法错误：找不到 {blend}", file=sys.stderr)
        return 2
    argv = ["--out", a.out, "--quiet"]
    if a.json:
        argv += ["--json", a.json]
    if a.hair_chain:
        argv += ["--hair-chain", a.hair_chain, "--segments", str(a.segments)]
    elif a.hair_bone:
        argv += ["--hair-bone", a.hair_bone]
    if a.dry_run:
        argv.append("--dry-run")
    if getattr(a, "merge_zones", False):
        argv.append("--merge-zones")
    if getattr(a, "no_rig", False):
        argv.append("--no-rig")
    p = in_blender(str(blend), _script("part_split"), argv, verbose=a.verbose)
    return min(p.returncode, 2)


def cmd_stretch(a) -> int:
    """按判定格出拉伸图（ADR-009 §二十.38/39）：只动一根骨，顶点按最大边比上色。"""
    blend = Path(a.blend)
    if not blend.exists():
        print(f"用法错误：找不到 {blend}", file=sys.stderr)
        return 2
    argv = ["--bone", a.bone, "--deg", str(a.deg), "--out", a.out]
    if a.focus:
        argv += ["--focus", a.focus]
    if a.tag:
        argv += ["--tag", a.tag]
    if a.scale:
        argv += ["--scale", str(a.scale)]
    p = in_blender(str(blend), _script("stretch_view"), argv, verbose=a.verbose)
    return min(p.returncode, 2)


def cmd_zonesplit(a) -> int:
    """单壳资产按主导骨族+高度带拆件（ADR-009 §二十.33）：只对「最大壳 ≥50%」的资产生效。"""
    blend = Path(a.blend)
    if not blend.exists():
        print(f"用法错误：找不到 {blend}", file=sys.stderr)
        return 2
    argv = []
    if not a.dry_run:
        argv += ["--out", a.out]
    if a.json:
        argv += ["--json", a.json]
    if a.dry_run:
        argv.append("--dry-run")
    if a.force:
        argv.append("--force")
    p = in_blender(str(blend), _script("zone_split"), argv, verbose=a.verbose)
    return min(p.returncode, 2)


def build_parser():
    """全部子命令的 argparse 定义（从 main 里抽出：1105 行的 main 里 1080 行是这个）。

    纯声明，不含任何执行逻辑；main 只负责 parse + 分派。
    """
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-v", "--verbose", action="store_true", help="打印子进程全部输出")
    common.add_argument("--no-cache", action="store_true",
                        help="关掉判词缓存（工作树没动也强制重跑）")

    ap = argparse.ArgumentParser(prog="run.py", description="3D 资产出库链路编排", parents=[common])
    sub = ap.add_subparsers(dest="cmd", required=True)

    _parse_gate(sub, common)
    _parse_bind(sub, common)
    _parse_skirt(sub, common)
    _parse_tex(sub, common)
    _parse_deliver(sub, common)
    _parse_docs(sub, common)
    _parse_render(sub, common)
    _parse_misc(sub, common)

    return ap


def _parse_gate(sub, common):
    """gate —— 26 个命令的声明（从 build_parser 按域切出，纯搬家）。"""
    g = sub.add_parser("gate", help="GLB 结构闸门（可选并联形态键探针：--morph-expect）", parents=[common])
    g.add_argument("path", nargs="?", default=".")
    g.add_argument("--out")
    g.add_argument("--morph-expect", default="",
                   help='并联形态键探针：name=key1,key2;name2=key（给了才跑；空=只跑结构闸门）')
    g.set_defaults(func=cmd_gate)

    u = sub.add_parser("audit", help="权重硬分段/错绑体检", parents=[common])
    u.add_argument("--blend", required=True)
    u.add_argument("--tol", type=float, default=0.08)
    u.add_argument("--out", help="机读读数落盘路径（可选）：两份，<out>.weight.json / <out>.misbind.json（R43-F7）")
    u.set_defaults(func=cmd_audit)

    na = sub.add_parser("normals", help="布片朝向体检：整片翻面 / 片内局部翻面 / 重复面（docs/780）",
                        parents=[common])
    na.add_argument("--blend", required=True)
    na.add_argument("--out", default=None)
    na.add_argument("--fix-consistency", dest="fix_consistency", action="store_true",
                    help="recalc_face_normals 统一片内绕序（不改整片朝向）")
    na.add_argument("--fix-flip", dest="fix_flip", default=None, help="修复后另存路径")
    na.add_argument("--strict", action="store_true", help="有 FLIPPED/DOUBLE ⇒ 退出码 3")
    na.set_defaults(func=cmd_normals)

    bs = sub.add_parser("solid", help="广义缠绕数判「骨在皮里」：开口/多层/自交三角汤也成立（docs/778）",
                        parents=[common])
    bs.add_argument("--blend", required=True)
    bs.add_argument("--out", default=None)
    bs.add_argument("--strict", action="store_true", help="有 OUT/THIN ⇒ 退出码 3")
    bs.set_defaults(func=cmd_solid)

    bc = sub.add_parser("cover", help="骨周围有没有皮：方位分桶数覆盖率（docs/782，能判单层壳）",
                        parents=[common])
    bc.add_argument("--blend", required=True)
    bc.add_argument("--out", default=None)
    bc.add_argument("--bins", type=int, default=0, help="方位桶数（默认 12）")
    bc.add_argument("--radius", type=float, default=None, help="固定半径 mm（默认按骨长自适应）")
    bc.add_argument("--isolate", default=None, help="只判该区间：leg.L / arm.R / hand.L")
    bc.add_argument("--strict", action="store_true",
                    help="有 OUT/THIN ⇒ 退出码 3（R46-F20：help 早已承诺但 parser 没注册、cmd 不下传，"
                         "同族 six 件 inside/weights 都有，补上）")
    bc.set_defaults(func=cmd_cover)

    vc = sub.add_parser("viewcompare", help="多版对比拼图：参考图顶行 + 每版一行（`view_compare.py` 的唯一入口）",
                        parents=[common])
    vc.add_argument("--models", nargs="*", default=[])
    vc.add_argument("--glob", default="")
    vc.add_argument("--ref-front", default="")
    vc.add_argument("--ref-auto", action="store_true", help="按资产槽位自动选参考：三视图输入源 → 整件三视图 → 权威源立绘")
    vc.add_argument("--ref-back", default="")
    vc.add_argument("--outdir", required=True)
    vc.add_argument("--views", default="front,back,right", help="side 会归一为 right")
    vc.add_argument("--mode", default="tex", choices=["tex", "gray"])
    vc.add_argument("--size", type=int, default=1024, help="单格边长；12-07 统一长边 1024")
    vc.add_argument("--front-axis", default="")
    vc.set_defaults(func=cmd_viewcompare)

    gd = sub.add_parser("guard", help="仓库级守卫编排：文档/入口/工具/口径（docs/796）",
                        parents=[common])
    gd.add_argument("--fast", action="store_true", help="跳过慢检查（toollint/docslint）")
    gd.add_argument("--only", default=None, help="逗号分隔：entry,spec,docs,tools")
    gd.set_defaults(func=cmd_guard)

    sp = sub.add_parser("spec", help="判据口径唯一出口：脚本常量 + 权威文档（docs/795）",
                        parents=[common])
    sp.add_argument("--md", action="store_true", help="输出 markdown 表")
    sp.add_argument("--check", action="store_true", help="查非权威文档里的阈值复述 + 常量名错值")
    sp.add_argument("--selfcheck", action="store_true", help="自检：每个判据抽一个阈值 +1，必须被检出")
    sp.set_defaults(func=cmd_spec)

    sg = sub.add_parser("splitgate", help="拆分形态门禁：绑定件/成品必须部件拆分（权威 docs/793）",
                        parents=[common])
    sg.add_argument("path", help=".blend 或 .glb")
    sg.add_argument("--strict", action="store_true", help="逐件都必须带绑定，不许豁免")
    sg.add_argument("--out", default=None)
    sg.set_defaults(func=cmd_splitgate)

    pg = sub.add_parser("bindgate", help="绑定闸门：分件占比/heat 覆盖/死骨/单骨吞权重（docs/1003）",
                        parents=[common])
    pg.add_argument("--blend", required=True)
    pg.add_argument("--json", default=None)
    pg.add_argument("--max-share", dest="max_share", type=float, default=None)
    pg.add_argument("--min-cov", dest="min_cov", type=float, default=None)
    pg.add_argument("--min-move-mm", dest="min_move_mm", type=float, default=None)
    pg.add_argument("--min-moved-verts", dest="min_moved_verts", type=int, default=None)
    pg.add_argument("--max-owner", dest="max_owner", type=float, default=None)
    pg.add_argument("--probe-bones", dest="probe_bones", default=None)
    # G8 真实 clip 逐件参与度（2026-12-07）：默认开；--clip-check 0 关；--clip-pick 指定几段
    pg.add_argument("--clip-check", dest="clip_check", default=None)
    pg.add_argument("--clip-pick", dest="clip_pick", default=None, help="逗号分隔的 action 名")
    pg.add_argument("--clip-step", dest="clip_step", type=int, default=None)
    pg.add_argument("--clip-max", dest="clip_max", type=int, default=None)
    pg.add_argument("--clip-dead", dest="clip_dead", type=float, default=None)
    # 形变模型自报（ADR §二十.11）：bbone（默认，按作者骨架测）/ lbs（折叠 B-Bone 段，等于 glTF/引擎）
    pg.add_argument("--deform-model", dest="deform_model", default=None,
                    choices=["bbone", "lbs"], help="除错口径；lbs 会把 B-Bone 多段骨折成单段再测")
    pg.add_argument("--hair-arm-exempt", dest="hair_arm_exempt", default=None,
                    choices=["auto", "0", "1"],
                    help="G7：长发件与臂骨无权重往来时，手臂格的 hair 变号记为姿势碰撞（默认不启用）")
    pg.add_argument("--probe-empty", dest="probe_empty", default=None,
                    help="G3 资产级豁免：这些探针骨本来就没几何（如半身像无手臂），记 SKIP 不判死")
    pg.add_argument("--torso-skin", dest="torso_skin", default=None, choices=["warn", "fail"],
                    help="G6t 里 skin 越线：warn=打印读数但不影响判词（默认），fail=判红")
    pg.add_argument("--torso-classes", dest="torso_classes", default=None,
                    help="G6t 类别口径（默认 cloth；cloth,skin 时把脊柱弯折下的皮肤也纳入）")
    pg.add_argument("--union", dest="union", default=None, choices=["0", "1", "auto", "all"],
                    help="并集口径：全资产同类件的边合成一套 p99.9/尖刺（拆件前后可比，ADR §二十.24）")
    pg.add_argument("--no-section", dest="no_section", action="store_true",
                    help="判红不自动出横切面图（默认 G6t FAIL 时出 *_section.png）")
    pg.add_argument("--section-matrix", choices=["0", "1"], default=None,
                    help="失败时是否生成切面矩阵；不改变判词或 JSON")
    pg.add_argument("--register", default=None, help="把 verdict/motion_smoke 落进 asset.json 的 checks.bindgate（U3 准入证据）")
    pg.set_defaults(func=cmd_bindgate)

    se = sub.add_parser("section", help="横切面对比：同一刀切两版权重/骨架，出一张左右对照图（ADR §二十.15）",
                        parents=[common])
    se.add_argument("--a", required=True, help="A 版 blend（通常是作者骨架原样）")
    se.add_argument("--b", required=True, help="B 版 blend（通常是折段/平滑后）")
    se.add_argument("--part", default="cloth_top")
    se.add_argument("--z", type=float, required=True, help="水平切割面高度（世界坐标 z）")
    se.add_argument("--bone", default="", help="摆哪根骨；空=rest")
    se.add_argument("--deg", type=float, default=0.0)
    se.add_argument("--out", required=True, help="输出合成图路径（png）")
    se.add_argument("--label-a", default="A")
    se.add_argument("--label-b", default="B")
    se.add_argument("--collapse-b", action="store_true", help="B 版先把多段 B-Bone 折成单段")
    se.add_argument("--scale", type=float, default=0.34, help="正交相机宽度（米）")
    se.add_argument("--px", type=int, default=620)
    se.add_argument("--hot", action="store_true", help="把 ratio>--hot-thr 的热边描成红线（单张也能看出撕在哪）")
    se.add_argument("--hot-thr", dest="hot_thr", type=float, default=2.5)
    se.set_defaults(func=cmd_section)

    pv = sub.add_parser("views", help="视觉联审：姿态矩阵×视角×热力 → 一格一标题的对照表（docs/1003）",
                        parents=[common])
    pv.add_argument("--blend", required=True)
    pv.add_argument("--outdir", required=True)
    pv.add_argument("--tag", default="views")
    pv.add_argument("--preset", default="arms", choices=["arms", "probe", "parts"])
    pv.add_argument("--states", default=None,
                    help="自定义姿态：骨名[=标签]:ax:az,...（逗号分隔）。preset 的骨名是硬编码 DEF-*，"
                         "同源带骨件（L_CalfTwist01 一类）用它取不了证")
    pv.add_argument("--views", default="front,side", help="逗号分隔：front/side/back/left/right/q34")
    pv.add_argument("--res", default="1024x1024", help="单格画布；12-07 统一单帧 1024²")
    pv.add_argument("--heat", action="store_true", help="热力着色（口径由 --heat-mode 定）")
    pv.add_argument("--heat-max", dest="heat_max", type=float, default=0.0,
                    help="0=自动（按跨状态峰值向上取整）；给数=固定量程 mm")
    pv.add_argument("--heat-mode", dest="heat_mode", default="stretch",
                    choices=["stretch", "disp"],
                    help="stretch=边长伸长（对刚体免疫，与 glb_probe 的 gt_edge 同口径，默认）；"
                         "disp=旧的相对 rest 位移（恒等于 2L·sin(θ/2)，只作对照）")
    pv.add_argument("--gate-mm", dest="gate_mm", type=float, default=0.0,
                    help="超线阈值；0=按 9mm/1m 身高自动（与 glb_probe 同源）")
    pv.add_argument("--no-sheet", dest="no_sheet", action="store_true")
    pv.add_argument("--bones", default=None,
                    help="骨架示意图：骨名逗号分隔或 all（DEF-*），叠在网格上；真值件请显式点名")
    pv.add_argument("--xray", action="store_true",
                    help="X 光：皮半透 + 骨不透明两遍合成（骨架示意图必开，否则骨被皮挡住）")
    pv.add_argument("--xray-alpha", dest="xray_alpha", type=float, default=0.25)
    pv.add_argument("--isolate", default=None, help="按件名前缀隔离（隐藏其余件）")
    pv.add_argument("--weight-bones", dest="weight_bones", default=None,
                    help="权重归属染色：按主导骨上色（骨名逗号分隔，第 1 个当灰色兜底）；"
                         "回答「这块头发跟哪根骨」，热力图答不了")
    pv.add_argument("--cross-mask", dest="cross_mask", default=None,
                    help="穿插取证染色：\"A前缀,B前缀\"，A=青、B=灰、B 真穿透 A 的顶点标红")
    pv.add_argument("--isolate-bone", dest="isolate_bone", default=None,
                    help="按骨权重切局部网（单件资产唯一可行的隔离），骨名逗号分隔")
    pv.add_argument("--margin", type=float, default=None, help="取景倍数（局部裁切后建议 1.8~2.4）")
    pv.set_defaults(func=cmd_views)

    stp = sub.add_parser("stretch",
                         help="按判定格出拉伸图（只动一根骨、顶点按最大边比上色；ADR-009 §二十.38）",
                         parents=[common])
    stp.add_argument("--blend", required=True)
    stp.add_argument("--bone", required=True)
    stp.add_argument("--deg", type=float, default=70.0)
    stp.add_argument("--focus", default=None, help="特写框哪一件（默认取顶点最多的那件）")
    stp.add_argument("--out", required=True, help="图片输出目录")
    stp.add_argument("--tag", default=None)
    stp.add_argument("--scale", type=float, default=None, help="特写正交视野（米）")
    stp.set_defaults(func=cmd_stretch)

    bi = sub.add_parser("inside", help="骨在不在皮里：骨段采样到最近表面的有符号距离（docs/778）",
                        parents=[common])
    bi.add_argument("--blend", required=True)
    bi.add_argument("--skin", type=float, default=2.0, help="贴皮门限（mm），低于它算风险")
    bi.add_argument("--out", default=None)
    bi.add_argument("--strict", action="store_true", help="有 BARE ⇒ 退出码 3")
    bi.set_defaults(func=cmd_inside)

    lm = sub.add_parser("limits", help="动作可用性体检：关节超限/同相/拉伸（docs/765）",
                         parents=[common])
    lm.add_argument("--blend", required=True)
    lm.add_argument("--clip", default="", help="逗号分隔 action 子串；空=全部")
    lm.add_argument("--out", default=None)
    lm.add_argument("--strict", action="store_true", help="有非 OK ⇒ 退出码 3")
    lm.set_defaults(func=cmd_limits)

    sy = sub.add_parser("symbols",
                        help="符号反查：_rigcheck 哪个脚本里有这个函数/类/模块（AST，只读；R44-F2）",
                        parents=[common])
    sy.add_argument("pattern", help="名字正则（不合法时按字面量搜）")
    sy.add_argument("--doc", action="store_true", help="docstring 也参与匹配")
    sy.add_argument("--tests", action="store_true", help="含 test_* 脚本")
    sy.add_argument("--limit", type=int, default=40, help="封顶条数，0=全部")
    sy.add_argument("--json", action="store_true", help="机读落 stdout")
    sy.set_defaults(func=cmd_symbols)

    rf = sub.add_parser("refs",
                        help="引用反查：谁 import / 字符串提到 / 台账登记了这个脚本，哪些 docs 引它（只读；R44-F3）",
                        parents=[common])
    rf.add_argument("target", help="脚本名或词干，如 uv_peek / uv_peek.py")
    rf.add_argument("--json", action="store_true", help="机读落 stdout")
    rf.set_defaults(func=cmd_refs)

    s3 = sub.add_parser("s3gate",
                        help="S3 白模体检总判定：焊接三数+逐件suspect+UV岛闸门+预算一条链，"
                             "pass/fail 进退出码与 --json（目视/参考图对照仍是人工出口，工具点名）",
                        parents=[common])
    s3.add_argument("path", help="生成件 .obj 或 .glb（FBX 先过 fbx_to_obj.py，docs/714）")
    s3.add_argument("--json", default=None, help="判定落 JSON（建议 reports/s3gate/<件名>.json）")
    s3.add_argument("--bind-intent", dest="bind_intent", choices=("bind", "static"), default="bind",
                    help="这件要不要绑：bind（默认，超 100 万面关绑定路线）/ static（静态高模，不判绑定死线）")
    s3.add_argument("--require-structure", dest="require_structure", action="store_true",
                    help="结构层（L1）三行无证据即 BLOCKED：S3 出口真闸；缺省只提醒不拦")
    s3.add_argument("--accept-struct", dest="accept_struct", default="",
                    help="逗号分隔的 STRUCT_* 代码：人工签收，签字进 JSON（配合 --require-structure）")
    s3.set_defaults(func=cmd_s3gate)

    of = sub.add_parser("objface",
                        help="白模朝向判据（无骨架 OBJ 进门侧：镜像拟合定左右轴 + 前后平侧投票定符号，纯 Python）",
                        parents=[common])
    of.add_argument("path", help="生成件 .obj（或 .glb）")
    of.add_argument("--json", dest="json_out", action="store_true", help="一行 JSON 机读")
    of.add_argument("--mode", default="strays", choices=("strays", "main_shell", "all"),
                    help="取点口径：剔离群碎屑（默认）/ 只最大壳 / 整云")
    of.add_argument("--render", default=None,
                    help="拉 Blender 沿拟合轴渲两张候选正面到该目录（符号待定时的收口）")
    of.set_defaults(func=cmd_objface)

    lp = sub.add_parser("loops",
                        help="关节带布线体检（002 §三「≥3 圈循环边」的可测化：quad 流/贯通率/密度，纯 Python）",
                        parents=[common])
    lp.add_argument("path", help="生成件 .obj")
    lp.add_argument("--json", default=None, help="读数落盘（建议 reports/joint_loops/<资产>.json）")
    lp.add_argument("--assume-apose", action="store_true", help="按标准比例取带，不搜截面极小值")
    lp.set_defaults(func=cmd_loops)

    od = sub.add_parser("objdiff", help="两个 OBJ 版本的体检数对比（焊没焊/碎块/UV/轴向），纯 Python",
                        parents=[common])
    od.add_argument("a")
    od.add_argument("b")
    od.add_argument("--json", default=None, help="Δ 表落 JSON（viewer F2 变体页用；不传=打屏）")
    od.set_defaults(func=cmd_objdiff)

    sd = sub.add_parser("shotdiff",
                        help="两张同帧 PNG 的数值差报告（均值/p95/超线面积/轮廓 IoU/单点最大+热点框；可出差异红图）",
                        parents=[common])
    sd.add_argument("a", help="改前 PNG")
    sd.add_argument("b", help="改后 PNG")
    sd.add_argument("--json", default=None, help="读数落盘（建议 reports/imgdiff/<名>.json）")
    sd.add_argument("--same-frame-px", type=int, default=1,
                    help="同帧门槛：前景包围盒四边差上限（默认 1px）")
    sd.add_argument("--over", type=int, default=32, help="面积读数阈值（灰阶，默认 32）")
    sd.add_argument("--mask", default=None, help="分区 Laplacian 的稳定 mask（可选）")
    sd.add_argument("--heatmap", default=None, help="差异红图输出 PNG（红=超线，黄=可见未超线）")
    sd.set_defaults(func=cmd_shotdiff)

    vs = sub.add_parser("viewselfcheck",
                        help="N 视图自洽闸（只读不渲）：正交标定/前背轮廓/左右镜像/连通块/反重复/色域",
                        parents=[common])
    gv = vs.add_mutually_exclusive_group(required=True)
    gv.add_argument("--shots", help="截图目录（自动认 *_front/_back/_left/_right/_side/_q34.png）")
    gv.add_argument("--map", help="显式映射：front=a.png,back=b.png,right=r.png")
    vs.add_argument("--json", default=None, help="读数落盘")
    vs.add_argument("--strict", action="store_true", help="warn 也判红")
    vs.add_argument("--bg-tol", type=int, default=12, help="不透明底背景色差阈值（默认 12）")
    vs.add_argument("--palette-min", type=float, default=None, help="色域 Jaccard 下限（默认 0.45）")
    vs.add_argument("--baseline-store", default=None, help="baseline_edges.json（C2 同帧边缘记录）")
    vs.add_argument("--asset-id", default=None, help="基线库资产键（默认目录名）")
    vs.add_argument("--env-hash", default=None, help="环境指纹（baseline-store 必填，避免错配）")
    vs.set_defaults(func=cmd_viewselfcheck)

    ck = sub.add_parser("check", help="跑一个「能落盘读数」的检查脚本，读数固定落 reports/checks/<名字>.json",
                        parents=[common])
    ck.add_argument("name", nargs="?", default=None, help="检查名（--list 看全部）")
    ck.add_argument("--list", action="store_true", help="列出全部检查名（含是否需要 serve / 会不会改盘）")
    ck.add_argument("--json-out", default=None, help="读数落点（默认 reports/checks/<名字>.json）")
    ck.add_argument("--args", nargs="*", default=None, help="透传给脚本的额外参数")
    ck.add_argument("--allow-write", action="store_true", help="会改盘的检查必须显式加这个")
    ck.add_argument("--print-cmd", action="store_true", help="只打印将要执行的命令，不跑")
    ck.set_defaults(func=cmd_check)

    dc = sub.add_parser("doctor", help="提交前体检：串跑 status+layout+docslint+table+toollint+critique+viewer+flowcheck+backup（只读秒级）",
                        parents=[common])
    dc.add_argument("path", nargs="?", default=".", help="仓库根")
    dc.add_argument("--asset", default=None,
                    help="可选：给 flowcheck 指定单资产目录（它是单资产体检，不给则 SKIP）")
    dc.add_argument("--tests", action="store_true",
                    help="把 test_*.py 也串进来跑（约 +26s，会打破 doctor 的「秒级」口径，故默认不跑）")
    dc.add_argument("--public", action="store_true",
                    help="公开 clone 形态：把「二进制/账仓不在盘」造成的结构性红降级为预期缺件（PUBLIC_EXPECTED），未登记的 red 照红")
    dc.add_argument("--write", action="store_true",
                    help="允许体检写盘：刷新 status.json 与 backup_manifest.sha256（默认只读，不写这两本账）")
    dc.set_defaults(func=cmd_doctor)

    st = sub.add_parser("selftest", help="跑 _rigcheck/test_*.py（cwd 固定主仓根，一次跑全并汇总）",
                        parents=[common])
    st.add_argument("--only", default="", help="只跑名字含此子串的测试件")
    st.add_argument("--probe-strict", action="store_true",
                    help="跑完测试后再以严格模式跑判据变异探针：存在盲区/SKIP/失败即 rc=1（发布前用）")
    st.set_defaults(func=cmd_selftest)


def _parse_bind(sub, common):
    """bind —— 17 个命令的声明（从 build_parser 按域切出，纯搬家）。"""
    bc = sub.add_parser("bindchain",
                        help="无骨架绑定链：重绑权重 → 裙骨 → torso 空间平滑 → 双闸（ADR-009 §十二）",
                        parents=[common])
    bc.add_argument("src", nargs="?", default=".", help="拆件+间隙后的 .blend（*_geo_parts_gap.blend）")
    bc.add_argument("--out", default=None, help="最终 blend（默认 <stem>_chain.blend）")
    bc.add_argument("--follow", type=float, default=0.18, help="裙轻跟随（默认 0.18）")
    bc.add_argument("--manifest", default="", help="breadth_manifest 目录/文件；给了就按件声明取窄/宽")
    bc.add_argument("--torso-radius", type=float, default=0.05,
                    help="torso 空间平滑半径（米，默认 0.05：步进扫描的膝点，见 ADR §十六）")
    bc.add_argument("--torso-iters", type=int, default=2, help="torso 平滑迭代（默认 2）")
    bc.add_argument("--roles", action="store_true",
                    help="（R8 后已为默认）件白名单走角色推断；保留以兼容旧命令行")
    bc.add_argument("--section-matrix", dest="section_matrix", default="auto",
                    choices=["auto", "0", "1"],
                    help="交付前自检：闸门判红时自动出一行切片矩阵（auto=只有 G6t 覆盖到躯干才出）")
    bc.add_argument("--union", dest="union", default=None, choices=["0", "1", "auto", "all"],
                    help="闸门用并集口径（不分件取百分位）：拆件/改拓扑前后唯一可比的尺")
    bc.add_argument("--fold-bbones", dest="fold_bbones", default="",
                    help="把名字含这些子串的多段 B-Bone 折成单段（逗号分隔；默认不折，只有作者骨架需要）")
    bc.add_argument("--keep-weights", dest="keep_weights", default="auto",
                    choices=["auto", "on", "off"],
                    help="资产已自带蒙皮时沿用权重（不 rebuild），只盖 provenance 戳。"
                         "auto=先探源覆盖率，≥99%% 且源已绑骨则 keep，否则 rebuild（ADR §二十.30）")
    bc.add_argument("--semantic-rig", action="store_true",
                    help="实验：语义骨族与可信侧别（重绑模式；不做无候选回填；自动留 trace）")
    bc.add_argument("--weight-trace", action="store_true",
                    help="旁路诊断：记录重绑选骨和各阶段静态权重契约，不改变动态闸或旧路线")
    bc.add_argument("--no-roles", action="store_true", help="关角色推断，回旧件名表")
    bc.add_argument("--no-manifest", action="store_true",
                    help="关清单覆盖层（默认自动使用 out 目录下的 breadth_*.json）")
    bc.add_argument("--torso-classes", dest="torso_classes", default=None,
                    help="G6t 躯干类别（默认 cloth；测皮肤过渡带要给 cloth,skin）")
    bc.add_argument("--split", default="none", choices=["none", "auto", "zones", "shells"],
                    help="收尾拆件：auto=先试 zonesplit（单壳资产按主导骨族切），被守卫挡回再 partsplit --merge-zones；"
                         "zones/shells=指定手法；none=不拆（ADR §二十.33/34）")
    bc.add_argument("--gate", default="1", help="跑完是否接 bindgate（0 关）")
    # 件内 Laplacian 迭代数。默认 8（ADR §二十.12 实测：unicorn skin 3.88→1.91、cloth LBS 2.58→1.81；
    # card1 1.76 / card2 1.82 / koharu 2.50 全部不变或更好）。0 = 关，用于复现旧读数。
    bc.add_argument("--smooth", type=int, default=8, help="重绑后件内 Laplacian 迭代数（0=关）")
    bc.set_defaults(func=cmd_bindchain)

    import spring_probe as _spring

    mp = sub.add_parser("multipart", help="原生多部件 GLB/OBJ：L0 结构闸 + 逐件 UV/岛/贴图/POT/小图/draw call（docs/751）",
                        parents=[common])
    mp.add_argument("path", nargs="?", default=".", help="单个 .glb / .obj 文件")
    mp.add_argument("--out", help="机读读数落盘路径（可选）")
    mp.set_defaults(func=cmd_multipart)

    fk = sub.add_parser("fkwalk", help="非 Rigify 骨架的 FK 走循环：骨名族映射 + 实测摆动轴（2026-12-09）",
                        parents=[common])
    fk.add_argument("--blend", required=True)
    fk.add_argument("--write", default=None, help="另存路径")
    fk.add_argument("--out", default=None, help="JSON 落盘")
    fk.add_argument("--frames", type=int, default=24)
    fk.add_argument("--leg", type=float, default=24.0)
    fk.add_argument("--knee", type=float, default=38.0)
    fk.add_argument("--arm", type=float, default=16.0)
    fk.set_defaults(func=cmd_fkwalk)

    bs2 = sub.add_parser("split", help="拆没拆件：对象数/材质数/最大连通壳占比（docs/789）",
                         parents=[common])
    bs2.add_argument("--blend", required=True)
    bs2.add_argument("--out", default=None)
    bs2.set_defaults(func=cmd_split)

    prt = sub.add_parser("retarget",
                         help="权重改派：把被外链骨吃掉的权重按距离场收回指定骨链（扭骨默认不作目标）")
    prt.add_argument("--blend", required=True)
    prt.add_argument("--parts", required=True, help="件名，逗号分隔（如 tripo_part_0）")
    prt.add_argument("--from", dest="from_re", required=True,
                     help="要收走的骨名正则，如 '^(L|R)_(Clavicle|Upperarm|Forearm|Hand)'")
    prt.add_argument("--to", required=True, help="目标骨链，逗号分隔（如 Head,Neck）")
    prt.add_argument("--power", type=float, default=3.0, help="距离场指数（同 weight_arm 口径）")
    prt.add_argument("--top", type=int, default=2, help="每顶点保留的目标骨数")
    prt.add_argument("--out", default=None, help="输出 blend（不给则只打印）")
    prt.add_argument("--report", default=None, help="JSON 报告")
    prt.add_argument("--dry-run", dest="dry_run", action="store_true")
    prt.add_argument("--allow-twist", dest="allow_twist", action="store_true",
                     help="允许把扭骨当改派目标（默认禁止：实测会让发件 0 → 1564）")
    prt.set_defaults(func=cmd_retarget)

    ps = sub.add_parser("skelbuild", help="无骨架→从几何建骨：T-pose 基座 → 手臂链（U2 前置）",
                        description="零骨架的资产在这里建骨位；不建 Armature、不绑权重")
    ps.add_argument("--in", dest="inp", required=True, help="T-pose 源件（obj/blend）")
    ps.add_argument("--out", required=True, help="输出 blend")
    ps.add_argument("--builder", default="rig_stub",
                    choices=["rig_stub", "rig_from_obj"],
                    help="rig_stub=整副基线骨（biped/chain）；rig_from_obj=单件手臂链（网格侧兜底）。"
                         "有同源带骨件时先走 joints_from_skeleton，本命令只在没有真值源时用")
    ps.add_argument("--preset", default="auto", choices=["auto", "biped", "chain"], help="rig_stub 专用")
    ps.add_argument("--weight", default="auto", choices=["none", "auto"], help="rig_stub 专用")
    ps.add_argument("--chain-n", dest="chain_n", type=int, default=0, help="rig_stub chain 段数")
    ps.add_argument("--json", default=None, help="rig_stub 关节表落盘")
    ps.add_argument("--render", default=None, help="取证图目录")
    ps.set_defaults(func=cmd_skelbuild)

    pr = sub.add_parser("repose", help="姿态重生：A 类只拉直骨架（哈希断言网格权重不变）+ B 类重绑（docs/1003）",
                        parents=[common])
    pr.add_argument("--rig", required=True, help="权重源 GLB（交付件）")
    pr.add_argument("--out", required=True, help="输出 .glb（同名 .blend/.manifest.json 一起出）")
    pr.add_argument("--t-obj", dest="t_obj", default=None,
                    help="B 类：生成端无动作 T 姿 OBJ；省略=A 类 skeleton-only")
    pr.add_argument("--rot", default="auto", help="试对齐角度：auto|0|90|-90|180")
    pr.add_argument("--trim-mm", dest="trim_mm", type=float, default=None)
    pr.add_argument("--no-blend", dest="no_blend", action="store_true")
    pr.add_argument("--no-straighten", dest="no_straighten", action="store_true")
    pr.add_argument("--force", action="store_true", help="带动画也允许改 rest（旧 clip 会全错）")
    pr.set_defaults(func=cmd_repose)

    ps = sub.add_parser("partsplit", help="按连通壳拆部件件（整模→N 件，保留权重/UV/材质/父子；docs/1003）",
                        parents=[common])
    ps.add_argument("--blend", required=True)
    ps.add_argument("--out", required=True, help="拆完落盘的 .blend")
    ps.add_argument("--json", default=None, help="件清单读数")
    ps.add_argument("--hair-bone", dest="hair_bone", default=None,
                    help="把长发整件刚性收回这根骨（如 DEF-spine.006）")
    ps.add_argument("--hair-chain", dest="hair_chain", default=None,
                    help="给长发件建 2 级链骨并挂到这根骨（如 DEF-spine.006）")
    ps.add_argument("--segments", type=int, default=2, help="链骨段数（默认 2）")
    ps.add_argument("--dry-run", dest="dry_run", action="store_true")
    ps.add_argument("--merge-zones", dest="merge_zones", action="store_true",
                    help="按 zone 合并成 ~9 件语义件（拆到 428 件时 G1 无意义）")
    ps.add_argument("--no-rig", dest="no_rig", action="store_true",
                    help="无骨架件：不读顶点组/不做骨名 zone，按高度带+中线判部位（ADR-009 L0）")
    ps.set_defaults(func=cmd_partsplit)

    zsp = sub.add_parser("zonesplit",
                         help="单壳资产按主导骨族+高度带拆件（破 G1 单件 100%%；ADR-009 §二十.33）",
                         parents=[common])
    zsp.add_argument("--blend", required=True)
    zsp.add_argument("--out", default=None, help="拆完落盘的 .blend（--dry-run 时可省）")
    zsp.add_argument("--json", default=None, help="件清单读数")
    zsp.add_argument("--dry-run", dest="dry_run", action="store_true", help="只报 zone 分布")
    zsp.add_argument("--force", action="store_true", help="关掉「最大壳 ≥50%%」守卫，强切已拆件资产")
    zsp.set_defaults(func=cmd_zonesplit)

    lp = sub.add_parser("limbprobe", help="肢体件特写探针：只框这段，出静息/摆后/差异三联图（docs/1022）",
                        parents=[common])
    lp.add_argument("path", help=".blend")
    lp.add_argument("--bone", required=True, help="foot.L / shin.R / thigh.L …（控制骨名或形变骨名均可）")
    lp.add_argument("--deg", type=float, default=35.0)
    lp.add_argument("--axis", default="X", choices=["X", "Y", "Z"])
    lp.add_argument("--outdir", default=None)
    lp.add_argument("--tag", default=None)
    lp.add_argument("--no-pair", action="store_true", help="只框这一侧，不并左右腿")
    lp.set_defaults(func=cmd_limbprobe)

    pb = sub.add_parser("prebind", help="绑前闸门（只读骨架）：臂下垂角 + 手骨→腿骨距 → OK/WARN/FAIL",
                        parents=[common])
    pb.add_argument("paths", nargs="*", help=".blend / .glb（可多个）")
    pb.add_argument("--json", dest="json_out", default=None, help="机读读数写到指定 json")
    pb.add_argument("--strict", action="store_true", help="WARN 也算阻塞（默认只挡 FAIL）")
    pb.add_argument("--selftest", action="store_true",
                    help="跑合成骨架自测（bpy、零资产；CI 用）")
    pb.set_defaults(func=cmd_prebind)

    wp = sub.add_parser("weights", help="动态权重探针：转控制骨，量「谁真的跟着动」（docs/778）",
                        parents=[common])
    wp.add_argument("--blend", required=True)
    wp.add_argument("--chain", default="hand,leg", help="hand/arm/leg，逗号分隔")
    wp.add_argument("--side", default="L,R")
    wp.add_argument("--deg", type=float, default=20.0)
    wp.add_argument("--thr", type=float, default=2.0, help="位移阈值（mm）")
    wp.add_argument("--out", default=None)
    wp.add_argument("--strict", action="store_true", help="有 LEAK/NO_GEOM ⇒ 退出码 3")
    wp.set_defaults(func=cmd_weights)

    wg = sub.add_parser("walkgen", help="程序化步态：轨迹+数值IK+脚掌压平（docs/766）",
                         parents=[common])
    wg.add_argument("--blend", required=True)
    wg.add_argument("--write", default=None, help="另存路径（不给只算不落盘）")
    wg.add_argument("--stride", type=float, default=300.0)
    wg.add_argument("--lift", type=float, default=60.0)
    wg.add_argument("--frames", type=int, default=60)
    wg.add_argument("--drop-stills", dest="drop_stills", action="store_true",
                    help="把幅度 <5mm 的定格动作改名 still_*")
    wg.add_argument("--out", default=None)
    wg.set_defaults(func=cmd_walkgen)

    sk = sub.add_parser("skel",
                        help="骨骼读数：蒙皮骨 rest/逐件权重/镜像基线 → reports/skel/*.skel.json"
                             "（重跑逐字一致，改骨挪权重可 diff）",
                        parents=[common])
    sk.add_argument("blend", nargs="?", default="", help="输入 .blend（成品区绑定工程）")
    sk.add_argument("--all", action="store_true", help="遍历 rigcheck-dist 各 asset.json 的 files.blend")
    sk.add_argument("--out", default=None, help="单件输出路径（默认 reports/skel/<stem>.skel.json）")
    sk.set_defaults(func=cmd_skel)

    rf = sub.add_parser("rigfit", help="绑前适配度预检：面数/面骨比/焊接/UV/翻面/材质，逐项判定+动作（OBJ 纯 Python，GLB 复用 glb_gate）",
                        parents=[common])
    rf.add_argument("path", help="生成件 .obj 或交付件 .glb")
    rf.add_argument("--bones", type=int, default=0,
                    help=f"按指定骨数预测面骨比（默认报 @{BUDGET_TIERS['pc']['bones']} 与 @{BONES_MIN} 两档）")
    rf.add_argument("--tier", default="pc", choices=sorted(BUDGET_TIERS), help="GLB 预算档位")
    rf.add_argument("--json", default="", help="机读判定落盘（R41-F2：S4 入口证据可固化，不再只靠 stdout）")
    rf.set_defaults(func=cmd_rigfit)

    qc = sub.add_parser("quickcheck",
                        help="单模型零配置体检：结构 + 面/骨预算（不要资产根、不要 asset.json、不要 Blender；装成包后是 `rigcheck quickcheck`）",
                        parents=[common])
    qc.add_argument("model", help="模型文件 .glb / .vrm")
    qc.add_argument("--target", default="pc", choices=sorted(BUDGET_TIERS),
                    help="目标平台预算档（与 budget/rigfit 同一套 BUDGET_TIERS）")
    qc.add_argument("--out", default="", help="报告目录（默认 ./.quickcheck）")
    qc.add_argument("--json", action="store_true", help="机读报告打到 stdout（同时照旧落盘）")
    qc.add_argument("--strict", action="store_true", help="WARN 也算失败（退出码 1，接 CI 用）")
    qc.set_defaults(func=cmd_quickcheck)

    pk = sub.add_parser("pkgcheck",
                        help="干净环境能装能跑的自检：依赖声明 / console 入口 / 公开样例 / README 命令",
                        parents=[common])
    pk.add_argument("--json", action="store_true", help="机读结果打到 stdout")
    pk.add_argument("--venv", action="store_true",
                    help="真建空 venv + pip install -e 再跑 README 两条命令（需联网，约 1 分钟）")
    pk.set_defaults(func=cmd_pkgcheck)

    hd = sub.add_parser("hand", help="手部验收一条命令（指数量/蹼比/跨链串/覆盖/动作档）",
                        parents=[common])
    hd.add_argument("--blend", required=True)
    hd.add_argument("--side", default="both")
    hd.add_argument("--expect", type=int, default=5)
    hd.add_argument("--curl", default="20,20,20")
    hd.add_argument("--out")
    hd.add_argument("--hand-mode", default="warn", choices=["warn", "fail"],
                    help="fail=红格阻断（WARN/SKIP 仍不拦）")
    hd.set_defaults(func=cmd_hand)

    wf = sub.add_parser("wforeign",
                        help="肢体异链权重门禁：D_foreign 数值零 + 本链权重中位下限（码内 §二十.103）",
                        parents=[common])
    wf.add_argument("--blend", required=True)
    wf.add_argument("--region", default="hand", choices=["hand", "foot"])
    wf.add_argument("--cross-mass", type=float, default=None, help="对侧权重质量上限（默认 0.005）")
    wf.add_argument("--limb-mass", type=float, default=None, help="同侧他肢质量上限（默认 0.02）")
    wf.add_argument("--chain-med", type=float, default=None, help="本链权重中位下限（默认 0.80）")
    wf.add_argument("--mode", default="fail", choices=["warn", "fail"])
    wf.add_argument("--out")
    wf.set_defaults(func=cmd_wforeign)


def _parse_skirt(sub, common):
    """skirt —— 4 个命令的声明（从 build_parser 按域切出，纯搬家）。"""
    import spring_probe as _spring   # 原来这条 import 落在 bindchain 块旁，切组后跟过来
    sp = sub.add_parser("spring", help="VRM SpringBone 探针：链节参数解析 + node 无头垂落/超调测量（docs/1114）",
                        parents=[common],
                        epilog="依赖安装（node_modules 不入库）：" + _spring.INSTALL_CMD)
    sp.add_argument("path", nargs="?", default=".", help="单个 .glb/.vrm 文件")
    sp.add_argument("--run", action="store_true", help="跑 node 运行时测量（默认只做纯 Python 解析，不开 node）")
    sp.add_argument("--tip", default="", help="tip 节点名（默认首链末节 joint）")
    sp.add_argument("--drive-bone", default="hips", help="阶跃驱动骨（默认 hips）")
    sp.add_argument("--static-frames", type=int, default=60, help="静止帧数（默认 60）")
    sp.add_argument("--step-frames", type=int, default=120, help="阶跃后帧数（默认 120）")
    sp.add_argument("--step-deg", type=float, default=20.0, help="驱动骨绕 Z 阶跃角（默认 20°）")
    sp.add_argument("--dt", type=float, default=1 / 60, help="固定步长秒（默认 1/60）")
    sp.add_argument("--node-modules", default="",
                    help="node_modules 目录（优先于 RIGCHECK_SPRING_NODE_MODULES 与默认 .work 路径）")
    sp.add_argument("--json", dest="json", default="", help="结构化读数落盘 JSON")
    sp.add_argument("--out", default="", help="同 --json（机读读数落盘路径）")
    sp.set_defaults(func=cmd_spring)

    si = sub.add_parser("springinject", help="注入 VRMC_springBone：发链拓扑反推 + 逐节参数 + 自检（ADR 二十.208）",
                        parents=[common])
    si.add_argument("src", help="已含 VRMC_vrm 的 .vrm.glb")
    si.add_argument("dst", help="输出 .vrm.glb")
    si.add_argument("--preset", default="mid", choices=["soft", "mid", "stiff"],
                    help="刚度预设（默认 mid）")
    si.set_defaults(func=cmd_springinject)

    cv = sub.add_parser("coverage-lian", help="覆盖表：哪些交付声明真的有判据（GAP 显式列出）",
                        parents=[common])
    cv.add_argument("--blend", default="", help="默认 ship_faithful/LIN_rigged_spring.blend")
    cv.add_argument("--no-pose", action="store_true", help="跳过 9 姿势方向不变量")
    cv.add_argument("--strict", action="store_true", help="GAP 也算失败（rc=3）")
    cv.set_defaults(func=cmd_coverage_lian)

    rl = sub.add_parser("rebuild-lian",
                        help="莲：建裙骨→注弹簧→一步闸→原子安装（30s；漏 env 就是炸毛，别手拼）",
                        parents=[common])
    rl.add_argument("--base", required=True, help="T-pose 基座 blend（如 lian_tpose/_work/lk3.blend）")
    rl.add_argument("--out", default="", help="中间件目录（默认临时目录）")
    rl.add_argument("--dest", default="/home/user/Doubao/chats/38459387452649218/lian_tpose/ship_faithful",
                    help="安装目标目录")
    rl.add_argument("--install", action="store_true", help="闸 PASS 后安装（默认只跑不装）")
    rl.add_argument("--force", action="store_true", help="覆盖已存在件（先备份到 _work/prev_<时间>）")
    rl.add_argument("--follow", type=float, default=0.18)
    rl.add_argument("--lock", type=float, default=0.12)
    rl.add_argument("--skirt-collider", action="store_true", help="加裙胶囊（默认不加：r=0.12 会把下摆顶塌）")
    rl.add_argument("--skirt-collider-r", type=float, default=0.08)
    rl.add_argument("--no-hair-field", action="store_true",
                    help="跳过发件连续权重场（默认开；关了就是 0/1 硬权重，邻壳会撕 30mm）")
    rl.add_argument("--normals-fix", action="store_true",
                    help="导出前跑 mesh_hygiene 修发件法线（默认关：实测对暗斑只值 0.4pt，翻面有风险）")
    rl.set_defaults(func=cmd_rebuild_lian)


def _parse_tex(sub, common):
    """tex —— 6 个命令的声明（从 build_parser 按域切出，纯搬家）。"""
    tx = sub.add_parser("texture", help="贴图/材质结构检查：PBR 槽位/外链闭合/尺寸·2的幂·材质数（docs/210 第一刀）",
                        parents=[common])
    tx.add_argument("path", nargs="?", default=".", help="单个 .glb 文件")
    tx.add_argument("--out", help="机读读数落盘路径（可选）")
    tx.add_argument("--tex-max", type=int, default=2048,
                    help="贴图边长上限，超过只告警不改退出码（默认 2048 = 交付口径 2K）")
    tx.set_defaults(func=cmd_texture)

    mo = sub.add_parser("morph", help="GLB 形态键探针：卡片件是否按约定带 target/键名/默认权重为 0（不开 Blender）",
                        parents=[common])
    mo.add_argument("path", nargs="?", default=".", help="单个 .glb 文件")
    mo.add_argument("--expect", default="", help='name=key1,key2;name2=key（例 "eyelid_L=blink;mouth_inner=open,smile"）')
    mo.add_argument("--out", help="机读读数落盘路径（可选）")
    mo.set_defaults(func=cmd_morph)

    ta = sub.add_parser("texaudit", help="贴图库存审计：版本/分辨率/通道，只认字节不认目录名（不开 Blender）",
                        parents=[common])
    ta.add_argument("path", nargs="?", default="rigcheck-assets", help="资产树根")
    ta.add_argument("--only", default="", help="只审计这些资产（逗号分隔）")
    ta.add_argument("--json", default=str(HERE / "reports" / "texture" / "textures.json"),
                    help="机读读数落盘（默认账仓 reports/texture/）")
    ta.add_argument("--md", action="store_true", help="同时写同名 .md 可读版")
    ta.add_argument("--quiet", action="store_true", help="只落盘不打印明细")
    ta.add_argument("--verify-pair", nargs=2, metavar=("A", "B"),
                    help="两件网格逐顶点比：判「名字说 A、内容是 B」的身份争议")
    ta.set_defaults(func=cmd_texaudit)

    ag = sub.add_parser("assetgate", help="资产闸门：texnormalize/toollint/claim_ledger/texaudit 一个入口（不开 Blender）",
                        parents=[common])
    ag.add_argument("--path", default=".", help="主仓根（默认当前目录）")
    ag.set_defaults(func=cmd_assetgate)

    tn = sub.add_parser("texnormalize", help="贴图存放/命名收敛：plan/apply/check（不开 Blender，docs/901）",
                        parents=[common])
    tn.add_argument("path", nargs="?", default="rigcheck-assets", help="资产树根")
    tn.add_argument("--plan", action="store_true", help="只出账不改盘")
    tn.add_argument("--apply", action="store_true", help="执行并把全量 op 落改名账")
    tn.add_argument("--check", action="store_true", help="只判违规（rc=1 可进闸门）")
    tn.add_argument("--only", default="", help="只处理这些资产（逗号分隔）")
    tn.add_argument("--out", default=None, help="计划 JSON 落盘路径")
    tn.set_defaults(func=cmd_texnormalize)

    rv = sub.add_parser("partreview", parents=[common],
                          help="GSD 审核工作台 P0/P1：面号保真门 + 只读 proxy（面号即原始 OBJ 面）")
    rv.add_argument("path", help="OBJ（或 proxy.json 配 --check）")
    rv.add_argument("--reconciled", default=None, help="reconciled.json（面→region 唯一来源）")
    rv.add_argument("--audit", action="store_true", help="跑 P0 门（全文件 + 100 面抽样）")
    rv.add_argument("--proxy", default=None, help="生成只读 proxy.json")
    rv.add_argument("--sample", type=int, default=100, help="抽样面数（默认 100）")
    rv.add_argument("--seed", type=int, default=None, help="抽样种子（固定可复现）")
    rv.add_argument("--check", action="store_true", help="校验已有 proxy")
    rv.add_argument("--out", default=None, help="P0 报告落盘")
    rv.set_defaults(func=cmd_partreview)

    pb = sub.add_parser("partblender", parents=[common],
                         help="GSD P0-b/P2：Blender 逐面核对面号 + 六向正交渲染（region 上色）")
    pb.add_argument("path", help="OBJ")
    pb.add_argument("--manifest", default=None, help="manifest.json（对壳数）")
    pb.add_argument("--reconciled", default=None, help="reconciled.json（渲染用面→region）")
    pb.add_argument("--render", default=None, help="渲染输出目录")
    pb.add_argument("--sample", type=int, default=100, help="抽样面数（默认 100）")
    pb.add_argument("--seed", type=int, default=20261214, help="抽样种子")
    pb.add_argument("--out", default=None, help="报告落盘")
    pb.set_defaults(func=cmd_partblender)

    pa_ = sub.add_parser("partadjudicate", parents=[common],
                         help="G3.1 人工语义裁决（--queue 看队列 / --decision 落新版本）")
    pa_.add_argument("path", nargs="?", help="reconciled json")
    pa_.add_argument("--queue", action="store_true", help="只打印审核队列")
    pa_.add_argument("--dry-run", dest="dry_run", action="store_true",
                     help="只算不写：应用裁决并跑 G3 契约，打印结果后退出")
    pa_.add_argument("--decision", help="裁决 json")
    pa_.add_argument("--manifest")
    pa_.add_argument("--out", help="新版本输出（已存在则拒写）")
    pa_.add_argument("--history-dir", dest="history_dir", help="旧版留档目录")
    pa_.set_defaults(func=cmd_partadjudicate)

    ps = sub.add_parser("partseg", parents=[common],
                        help="结构候选切分（折角+连通性，不产出语义名）")
    ps.add_argument("path", help="obj")
    ps.add_argument("--crease", type=float, default=40.0, help="折角阈值（度），默认 40")
    ps.add_argument("--min-faces", dest="min_faces", type=int, default=500,
                    help="小于该面数的块记碎片，不做候选")
    ps.add_argument("--manifest")
    ps.add_argument("--out", help="候选 json 落盘")
    ps.set_defaults(func=cmd_partseg)

    px = sub.add_parser("partaxis", parents=[common],
                        help="旧 z 轴读数失效闸（VERIFIED 之外一律 INVALIDATED_AXIS_ERROR）")
    px.add_argument("path", help="候选 json 目录或单文件")
    px.add_argument("--out", help="失效台账 json 落盘")
    px.set_defaults(func=cmd_partaxis)

    pm_ = sub.add_parser("partmeasure", parents=[common],
                         help="身体尺寸读数（腰围/腿长/脚长代理量，不命名）")
    pm_.add_argument("path", help="obj")
    pm_.add_argument("--step", type=float, default=5.0, help="剖面步长 mm，默认 5")
    pm_.add_argument("--waist-band", dest="waist_band", default="0.50,0.75",
                     help="腰段归一化高度区间，默认 0.50,0.75")
    pm_.add_argument("--min-verts", dest="min_verts", type=int, default=30,
                     help="接地块最小顶点数，默认 30")
    pm_.add_argument("--out", help="读数 json 落盘")
    pm_.set_defaults(func=cmd_partmeasure)

    ps_ = sub.add_parser("partsymmetry", parents=[common],
                        help="左右不对称读数（面积 delta + 镜像形状远点占比）")
    ps_.add_argument("path", help="obj")
    ps_.add_argument("--bands", default="0-15,15-30,30-45,45-60,60-80,80-110",
                     help="高度带 mm，逗号分隔，默认脚部 0–110")
    ps_.add_argument("--flag", type=float, default=None, help="面积 delta 的 FLAG 阈值")
    ps_.add_argument("--out", help="读数 json 落盘")
    ps_.set_defaults(func=cmd_partsymmetry)

    psm = sub.add_parser("partsymmissing", parents=[common],
                         help="镜像缺失候选（对侧未选面，待人工审查，不认领）")
    psm.add_argument("path", help="obj")
    psm.add_argument("override", help="已选面集 json（含 selected_face_ids）")
    psm.add_argument("--band", default="15-60", help="高度带 mm，默认 15-60")
    psm.add_argument("--tol", type=float, default=3.5, help="候选对应阈值 mm，默认 3.5")
    psm.add_argument("--out", help="候选 json 落盘")
    psm.set_defaults(func=cmd_partsymmissing)

    pg = sub.add_parser("partbinding", parents=[common],
                        help="G4 硬门禁：绑定计划反查 confirmed region / 面集 / SHA")
    pg.add_argument("path", help="binding plan json")
    pg.add_argument("--reconciled", required=True)
    pg.add_argument("--manifest")
    pg.set_defaults(func=cmd_partbinding)

    pr = sub.add_parser("partregion", parents=[common],
                         help="GSD 阶段三：region 层 + 人工裁决合并（G3 覆盖/冲突/版本/父子）")
    pr.add_argument("path", help="manifest.json（--check 时给 reconciled.json）")
    pr.add_argument("--overrides", default=None, help="人工标注 manual_override.json（非 --check 时必填）")
    pr.add_argument("--candidates", default=None, help="几何候选 candidates.json（只作证据）")
    pr.add_argument("--manifest", default=None, help="--check 时用于比对的 manifest.json")
    pr.add_argument("--out", default=None, help="reconciled.json 落盘路径")
    pr.add_argument("--check", action="store_true", help="校验 reconciled（G3）")
    pr.set_defaults(func=cmd_partregion)

    pc = sub.add_parser("partclassify", parents=[common],
                         help="GSD 阶段二：几何候选规则（只提候选不写结论，方向性语义禁止）")
    pc.add_argument("path", help="manifest.json（--check 时给 candidates.json）")
    pc.add_argument("--manifest", default=None, help="--check 时用于比对的 manifest.json")
    pc.add_argument("--out", default=None, help="candidates.json 落盘路径")
    pc.add_argument("--check", action="store_true", help="校验 candidates（G2）")
    pc.set_defaults(func=cmd_partclassify)

    pm = sub.add_parser("partmanifest", parents=[common],
                        help="GSD 第一阶段面级基线：obj → manifest + G1 覆盖率断言（只读，不开 Blender）")
    pm.add_argument("path", help="obj 路径（配 --check 时给 manifest.json）")
    pm.add_argument("--out", default=None, help="manifest 落盘路径（不给只打印）")
    pm.add_argument("--check", action="store_true", help="把 path 当 manifest 校验 G1（含 STALE 版本绑定）")
    pm.set_defaults(func=cmd_partmanifest)

    tp = sub.add_parser("texprobe", help="blend 里的贴图还在不在（重导前门禁，docs/808）", parents=[common])
    tp.add_argument("blend")
    tp.add_argument("--json", default=None, help="读数落盘（建议 reports/tex/<件名>.json）")
    tp.set_defaults(func=cmd_texprobe)

    tl = sub.add_parser("texlink", help="按 tripo「贴图生成*」包给 blend 补 PBR 四通道（默认只报，docs/809）",
                        parents=[common])
    tl.add_argument("--blend", required=True)
    tl.add_argument("--apply", action="store_true", help="真接节点（必须同时给 --out）")
    tl.add_argument("--out", default=None, help="另存路径（不动原 blend）")
    tl.add_argument("--strict", action="store_true", help="找不到贴图包时 rc=1")
    tl.set_defaults(func=cmd_texlink)

    ts = sub.add_parser("texstamp", help="给 asset.json 补 files.glb_tex（用哪套贴图/分辨率/通道 sha，docs/811）",
                        parents=[common])
    ts.add_argument("--write", action="store_true", help="写回 asset.json（先备份 .bak）")
    ts.add_argument("--json", default=None, help="把建议块落成 JSON 清单")
    ts.set_defaults(func=cmd_texstamp)

    mt = sub.add_parser("material",
                        help="标素材/摘素材标记（A7，docs/1006 §四）：写/删资产根 素材.json，"
                             "NOT_DELIVERED 黄旗随 status 重算消音",
                        parents=[common])
    mt.add_argument("--asset", required=True, help="资产目录名（仓库根下）")
    mt.add_argument("--path", default=str(ROOT), help="仓库根（默认本仓库）")
    mt.add_argument("--reason", default="", help="为什么按素材收（不填也行，建议写）")
    mt.add_argument("--remove", action="store_true", help="摘掉素材标记，回验收轨")
    mt.set_defaults(func=cmd_material)


def _parse_deliver(sub, common):
    """deliver —— 7 个命令的声明（从 build_parser 按域切出，纯搬家）。"""
    b = sub.add_parser("budget", help="入场预算：面数/骨数/面骨比（不是出库闸门）", parents=[common])
    b.add_argument("path", nargs="?", default=".", help="资产树或单个 asset.json")
    b.add_argument("--tier", default="pc", choices=sorted(BUDGET_TIERS),
                   help="目标档位：quest / vrchat-pc / mobile / pc")
    b.add_argument("--json", default="", help="机读读数落盘（R41-F2：供 manifest/status 固化，不再只靠 stdout）")
    b.set_defaults(func=cmd_budget)

    l = sub.add_parser("layout", help="存放规范闸门：目录形状/中间件/asset.json 唯一性", parents=[common])
    l.add_argument("path", nargs="?", default=".", help="资产树根或单个资产目录")
    l.add_argument("--json", help="把全部记录写到这个 json")
    l.set_defaults(func=cmd_layout)

    d = sub.add_parser("deliver", help="结构→绑定→形变→动作→asset.json", parents=[common])
    d.add_argument("--asset", required=True, help="资产 id，如 ch_congyu")
    d.add_argument("--blend", required=True)
    d.add_argument("--glb", required=True)
    d.add_argument("--out", required=True, help="asset.json 路径（放资产目录，不是 模型输出）")
    d.add_argument("--kind", default="character")
    d.add_argument("--source", default="")
    d.add_argument("--outfit", default="",
                   help="多服饰：本次交付写 asset.json 的 files.outfits.<服装>，不覆盖顶层主服装指针")
    d.add_argument("--primary-outfit", default="",
                   help="多服饰：声明顶层 files 属于哪套服装（files.primary_outfit）")
    d.add_argument("--note", action="append", default=[])
    d.add_argument("--gen", action="append", default=[], metavar="K=V",
                   help="生成端信息直通 manifest：vendor=hunyuan model=3.0 topology=triangle")
    d.add_argument("--gen-variant", action="append", default=[], metavar="PATH|VERDICT|NOTE",
                   help="同资产多个生成件（--gen variants），可重复")
    d.add_argument("--deg", type=float, default=45.0)
    d.add_argument("--step", type=int, default=4)
    d.add_argument("--poses", action="store_true",
                   help="形变步追加命名复合姿态（抬臂/步行等），对接 forge 的绑定验收口径")
    d.add_argument("--hand", default="",
                   choices=["auto", "warn", "fail"],
                   help="手部验收（hand_accept）并联进交付链：auto/warn 只记账，fail 用红格阻断")
    d.add_argument("--s3gate", default="",
                   help="可选：s3gate.py --json 报告；透传 manifest 冻结 checks.s3gate。"
                        "填 auto = deliver 自己在交付 GLB 上跑一遍（3–4s，只记录不拦交付）")
    d.add_argument("--defects", choices=("", "auto", "strict"), default="",
                   help="缺陷账：auto=跑 defect_inv 落 _defects.json 并打判词（不拦交付）；"
                        "strict=render 硬线（同件 ≥2mm 自交 0 且翻转 0）不过就拒交付")
    d.add_argument("--shots", choices=("", "auto"), default="",
                   help="复检现状图：auto=固化前渲一份四视图 contact 到 <件目录>/体检图/交付现状/，"
                        "manifest 冻结 checks.shots（图/数分工的图那一半）。失败只落 error.log 不拦交付。"
                        "留空 = 新件（asset.json 尚不存在）默认 auto，老件默认关——老件重交付显式 --shots auto")
    d.add_argument("--shots-size", type=int, default=512,
                   help="--shots auto 的分辨率（默认 512，与截图栈验收档同口径）")
    d.add_argument("--shots-front-axis", default="",
                   help="--shots auto 的正面轴覆盖（-Y 写作 --shots-front-axis=-Y）；"
                        "不给则按骨架自动判，方向判反的件要显式给")
    d.add_argument("--bind-intent", dest="bind_intent", choices=("bind", "static"), default="bind",
                   help="static=静态展示件：跳过绑定/形变/动作三步，asset.json 写 bind=na")
    d.add_argument("--from", dest="from_step", default="", metavar="STEP",
                   choices=("",) + DELIVER_STEPS,
                   help="范围重跑：从这一步起（split/gate/bind/deform/anim）。"
                        "之前的步不跑，读盘上那份旧报告并打印文件名+写盘时间。"
                        "改完 bind 只想重跑 bind 时用 `--from bind`")
    d.add_argument("--to", dest="to_step", default="", metavar="STEP",
                   choices=("",) + DELIVER_STEPS,
                   help="范围重跑：跑到这一步为止，**不固化 asset.json**（半程固化=把没量全的件"
                        "写成已交付）。配合 --from 只跑中间一段")
    d.add_argument("--dry-run", dest="dry_run", action="store_true",
                   help="只打印计划表：哪几步会跑、哪几步复用哪份旧文件（带写盘时间），一行脚本都不跑")
    d.set_defaults(func=cmd_deliver)

    ex = sub.add_parser("exportassert", help="导出前断言：影响≤4/无PreserveVolume/手单骨/骨长比例（glTF=LBS）",
                        parents=[common])
    ex.add_argument("--blend", required=True)
    ex.add_argument("--tier", default="pc", choices=["pc", "mobile", "vrchat"])
    ex.add_argument("--waiver", default=None, help="受控豁免的断言名，逗号分隔（目前只接受 A4）")
    ex.add_argument("--reason", default=None, help="豁免理由（写进 waiver 记录）")
    ex.add_argument("--trigger", default=None, help="升级触发条件（出现即转必修）")
    ex.set_defaults(func=cmd_exportassert)

    ge = sub.add_parser("glb_export",
                        help="blend→glb 轻导出（12-04 新政策）：云端拿到 blend 后重建 glb 跑探针，"
                             "不重跑 deliver、不洗 known_limits",
                        parents=[common])
    ge.add_argument("blend", help="输入 .blend（成品区仓 clone 即得）")
    ge.add_argument("--out", default=None, help="输出 .glb（默认 blend 同目录同名）")
    ge.add_argument("--mesh", default=None, help="指定主蒙皮网格名（默认顶点数最多）")
    ge.add_argument("--arm", default=None, help="指定骨架名（默认 DEF- 骨最多）")
    ge.add_argument("--all", dest="all_meshes", action="store_true",
                    help="导出全部蒙皮网格（拆件件多对象交付用；默认只导顶点最多的一件）")
    ge.add_argument("--force", action="store_true", help="允许覆盖同名 glb")
    ge.set_defaults(func=cmd_glb_export)

    na = sub.add_parser("new-asset",
                        help="一键建资产脚手架（142 E6）：按 138 槽位 + 124 命名规范 mkdir，说明.md 指 S0；生成件进门再跑 genintake",
                        parents=[common])
    na.add_argument("name", help="资产目录名，如 千恋万花-新角色")
    na.add_argument("--series", default=None)
    na.add_argument("--outfit", default=None)
    na.add_argument("--target", default=None)
    na.add_argument("--format", dest="fmt", default=None)
    na.add_argument("--multi", action="store_true")
    na.add_argument("--plan", default=None)
    na.add_argument("--source", default=None, help="已知生成端-版本：如 tripo3d-p2")
    na.add_argument("--root", default=None,
                    help="资产根（默认自动探测资源区 rigcheck-assets；嵌套 B / 平级 A 都认）")
    na.add_argument("--dry", action="store_true", help="只打印将建什么，不落盘")
    na.set_defaults(func=cmd_newasset)

    on = sub.add_parser("outfit-new",
                        help="给已有资产新增服装层（S0 收件前）：建槽位 + 归位权威源立绘 + 登记 refs；默认干跑加 --write 落盘",
                        parents=[common])
    on.add_argument("asset", help="资产目录名或路径")
    on.add_argument("outfit", help="新服装名")
    on.add_argument("--art", default=None, help="权威源立绘（相对资产目录或绝对路径）")
    on.add_argument("--extra", action="append", default=[],
                    help="补充参考图（可重复），落 参考图/补充参考/")
    on.add_argument("--root", default=None, help="资产根（默认探测资源区 rigcheck-assets）")
    on.add_argument("--ledger", default=None, help="asset.json 路径（默认自动探测成品区）")
    on.add_argument("--write", action="store_true", help="落盘（默认干跑）")
    on.set_defaults(func=cmd_outfit_new)

    vm = sub.add_parser("vrm",
                        help="VRM 1.0 骨名映射注入（ADR-001 样板，docs/728）：rigged GLB → 加 VRMC_vrm 扩展，"
                             "不动几何/权重/动画；注入后重跑探针数字应逐毫一致",
                        parents=[common])
    vm.add_argument("glb", help="输入 GLB（已含 DEF-* 骨架，如交付件）")
    vm.add_argument("--out", required=True, help="输出 VRM-ready GLB")
    vm.add_argument("--name", default="", help="VRM meta.name（默认取文件名）")
    vm.add_argument("--author", default="assets-3d-model", help="VRM meta.authors[0]")
    vm.set_defaults(func=cmd_vrm)   # --verbose 走 common（-v）


def _parse_docs(sub, common):
    """docs —— 22 个命令的声明（从 build_parser 按域切出，纯搬家）。"""
    cr = sub.add_parser("criteria", help="判据外置层：show / check / eval / delta（阈值进 JSON）",
                        parents=[common])
    cr.add_argument("rest", nargs=argparse.REMAINDER, help="show PATH / check PATH / eval --criteria … --metrics …")
    cr.set_defaults(func=cmd_criteria)

    dj = sub.add_parser("dojo", help="资产修模练习场：程序化缺陷件 + 100 分制评分（PASS≥95）",
                        parents=[common])
    dj.add_argument("rest", nargs=argparse.REMAINDER, help="setup --dir … / grade --dir … [--candidate …]")
    dj.set_defaults(func=cmd_dojo)

    sn = sub.add_parser("skillnum", help="绑定技能包里是否残留旧阶段号 S2/S3/S4/S5（docs/816）", parents=[common])
    sn.add_argument("--strict", action="store_true", help="有残留时 rc=1（有违规；2 只用于「没判成」）")
    sn.set_defaults(func=cmd_skillnum)

    st = sub.add_parser("stages", help="绑定阶段单源表；--check 校验 SKILL/792 与它一致（docs/817）", parents=[common])
    st.add_argument("--check", action="store_true", help="校验各文档阶段表述，不一致 rc=1（有违规；2 只用于「没判成」）")
    st.set_defaults(func=cmd_stages)

    sx = sub.add_parser("skillxref", help="技能卡↔执行层对账：子命令/判词/证据位/交付闸（docs/818）", parents=[common])
    sx.set_defaults(func=cmd_skillxref)

    ld = sub.add_parser("ledgerdrift", help="账本 verdict 与首屏 verdict 的方向性偏差（docs/819，只读）", parents=[common])
    ld.set_defaults(func=cmd_ledgerdrift)

    fe = sub.add_parser("forensics", help="形变超线边归因（GLB 直读，不开 Blender）", parents=[common])
    fe.add_argument("--glb", required=True)
    fe.add_argument("--bone", default=None, help="只测名字含该子串的骨")
    fe.add_argument("--deg", type=float, default=45.0)
    fe.add_argument("--top", type=int, default=15)
    fe.add_argument("--max-poses", type=int, default=None)
    fe.add_argument("--rows", action="store_true", help="JSON 保留全部姿态明细")
    fe.add_argument("--out", default=None)
    fe.set_defaults(func=cmd_forensics)

    br = sub.add_parser("brief", help="单资产简报：阶段指针/known_limits 全文/该读文档/.work 清单（只读，不开 Blender）",
                        parents=[common])
    br.add_argument("path", nargs="?", default=".", help="资产树根")
    br.add_argument("--asset", default="", help="资产目录名子串，如 芦花 / luhua")
    br.set_defaults(func=cmd_brief)

    dl = sub.add_parser("docslint", help="文档层一致性：README 收录双向/docs 互引悬空/STAGE_DOCS 分发指向存在性/清单条目链接形态",
                        parents=[common])
    dl.add_argument("path", nargs="?", default=".", help="仓库根")
    dl.add_argument("--fix", action="store_true",
                    help="把全量清单首列裸文件名 `NNN-xxx.md` 就地转成真链接 [x](x)（只动清单章节，先修后查）")
    dl.set_defaults(func=cmd_docslint)

    de = sub.add_parser("dead-evidence", help="死证据指针存量债清单（219 料出库后 docs 里的死链，销账用）",
                        parents=[common])
    de.add_argument("path", nargs="?", default=".", help="仓库根")
    de.add_argument("--json", action="store_true", help="机读输出")
    de.set_defaults(func=cmd_dead_evidence)

    tl = sub.add_parser("toollint", help="工具索引覆盖率：_rigcheck/*.py 是否都在 docs/016 挂过一行",
                        parents=[common])
    tl.add_argument("path", nargs="?", default=".", help="仓库根")
    tl.add_argument("--provenance-out", default=None, help="把结论 + 输入来源指纹落成 json")
    tl.add_argument("--read-mode", default="worktree", choices=("worktree", "index", "committed"),
                    help="声明本次实际读的是哪棵树（CI 用 committed）")
    tl.set_defaults(func=cmd_toollint)

    tb = sub.add_parser("table", help="文档生成块：机器可导出片段的生成/校验（--write 重写 / 默认只报）",
                        parents=[common])
    tb.add_argument("path", nargs="?", default=".", help="仓库根")
    # --write 与 --check 互斥：前者改盘、后者只比对（CI 走 --check）。
    # 默认（两个都不给）本来就等于 --check，但 docs 里到处写的是 `table --check`，
    # 而 argparse 之前根本不认这个旗标——照文档敲命令会直接 usage 报错。
    tb_g = tb.add_mutually_exclusive_group()
    tb_g.add_argument("--write", action="store_true", help="按现算结果重写所有 <!-- auto:xxx --> 块")
    tb_g.add_argument("--check", action="store_true",
                      help="只比对不写（CI 用；默认行为，显式给出便于流水线自证）")
    tb.add_argument("--allow-shrink", action="store_true",
                    help="允许「数据行数掉一半以上/真源不在盘」的覆盖（仅资产退役时用，默认拒写）")
    # 增量：只重算指定块（可重复）。213s 的全量 --write 里 tool-index 56s / docs-index 8.8s，
    # 改一行文档头时只该付那 8.8s，不该陪跑全树扫描。
    tb.add_argument("--only", action="append", default=None, metavar="BLOCK",
                    help="只重算指定生成块（如 --only docs-index，可重复）")
    # 指针重写实测 122s 且通常 0 处改动；块重写与指针修正是两件事，给个显式退出口。
    tb.add_argument("--skip-pointer", action="store_true",
                    help="跳过散文里的旧脚本名重写（实测常 0 处，122s）")
    tb.set_defaults(func=cmd_table)

    hl = sub.add_parser("health", help="入口网格健康检查（只读）：3F/V、重复顶点率、连通岛中位；只建议 weld 不执行（docs/1071）",
                        parents=[common])
    hl.add_argument("src", help="blend 或 glb 路径")
    hl.add_argument("--json", dest="json_out", default=None, help="机读读数写到指定 json")
    hl.add_argument("--dup", type=float, default=None, help="重复顶点判定距离（默认 1e-4）")
    hl.set_defaults(func=cmd_health)

    st = sub.add_parser("step", help="块界/件界位移阶跃（只读）：4 个极端姿态下的位移比、绝对 mm、按间距分桶",
                        parents=[common])
    st.add_argument("blend", help="已绑权重的 blend")
    st.add_argument("--json", dest="json_out", default=None, help="机读读数写到指定 json")
    st.set_defaults(func=cmd_step)

    mg = sub.add_parser("magnitude",
                        help="形变量级报告项：峰值mm / 超线边 / 每千面 + 同资产回归（docs/738 方案 B；只报不改判）",
                        parents=[common])
    mg.add_argument("--asset", default=None, help="只报名字含此子串的资产（默认全树）")
    mg.add_argument("--json", dest="json_out", default=None, help="机读读数写到指定 json")
    mg.set_defaults(func=cmd_magnitude)

    dd = sub.add_parser("docdup", help="文档近重复检测：同一结论带数字养在 N 处（与 docgen「数字只活在一处」互补）",
                        parents=[common])
    dd.add_argument("path", nargs="?", default=".", help="仓库根")
    dd.add_argument("--include-notes", action="store_true",
                    help="把资产 说明.md 也纳入扫描（默认排除：手写阶段指针样板会误报）")
    dd.add_argument("--contain-pct", type=float, default=40.0,
                    help="文件对包含率阈值（%%，默认 40：较小文件的 40%% 片段在另一个里）")
    dd.add_argument("--min-sent", type=int, default=24,
                    help="跨文件逐字同句的最短长度（默认 24 字，越低误报越多）")
    dd.set_defaults(func=cmd_docdup)

    du = sub.add_parser("dedup", help="统一查重：一条命令聚合三层（文件重复/文档结论/接手悬空），只读不阻断",
                        parents=[common])
    du.add_argument("path", nargs="?", default=".", help="仓库根")
    du.add_argument("--min-size-kb", type=int, default=1, help="重复文件检测的最小文件 KB（默认 1）")
    du.add_argument("--top", type=int, default=10, help="每层最多列几条明细（默认 10）")
    du.add_argument("--include-notes", action="store_true", help="文档层把资产 说明.md 也纳入（默认排除）")
    du.add_argument("--skip-docs", action="store_true", help="跳过第②层文档结论查重")
    du.add_argument("--refresh-status", action="store_true", help="第③层前先重跑 status（会写 status.json；默认读现成）")
    du.add_argument("--json", dest="json_out", default=None,
                    help="把文件级读数写到指定 json（默认 _rigcheck/reports/dedup_files.json）")
    du.set_defaults(func=cmd_dedup)

    tf = sub.add_parser("topofl",
                        help="布线规则度：四边面翻转/奇异点连片/相邻面积比/边长CV（只读，不开 Blender）",
                        parents=[common])
    tf.add_argument("mesh", nargs="*", help="一个或多个 .obj（源件/成品件都行）")
    tf.add_argument("--tree", default=None, help="扫这棵树下的全部 *.obj")
    tf.add_argument("--json", dest="json_out", default=None, help="读数落盘到指定 json")
    tf.add_argument("--ref", default=None, help="参考件 obj：测双向表面偏差并判是否同源")
    tf.set_defaults(func=cmd_topoflow)

    cr = sub.add_parser("critique", help="锐评结论台账校验：预先声明的主题域 + 三档 + 证据必挂 + 落地必填",
                        parents=[common])
    cr.add_argument("path", nargs="?", default=".", help="仓库根")
    cr.add_argument("--provenance-out", default=None, help="把本次结论 + 来源指纹落成 json")
    cr.add_argument("--read-mode", default="worktree", choices=("worktree", "index", "committed"),
                    help="声明本次实际读的是哪棵树（不许猜）")
    cr.add_argument("--baseline", default=None,
                    help="棘轮基线 json：来源指纹不一致/缺失则拒绝采纳（退出码 3）")
    cr.set_defaults(func=cmd_critique)

    fc = sub.add_parser("flowcheck", help="单资产 S0–S6 流程完整性体检（抓漏步骤/带病前进；全树请逐个资产跑）",
                        parents=[common])
    fc.add_argument("asset", help="资产目录（单资产：取件策略会抓目录内第一个 OBJ + 绑定成品 DEC 指针 GLB）")
    fc.add_argument("--json", dest="json_out", default=None,
                   help="机读读数落盘到指定 json（R46-F22：此前 run.py 入口截断了 flowcheck.py 的 --json，透传后接得进闸门）")
    fc.set_defaults(func=cmd_flowcheck)

    sn = sub.add_parser("snapshot",
                        help="闸门读数快照 + 差集（只读归因：哪项变了、落在谁的域；不重跑慢闸门）",
                        parents=[common])
    sn.add_argument("--dry-run", action="store_true", help="现算并比，不写盘")
    sn.add_argument("--show", action="store_true", help="只读盘上最新快照，不现算")
    sn.add_argument("--json-out", default=None,
                    help="快照落点（默认 reports/checks/snapshot.json）")
    sn.set_defaults(func=cmd_snapshot)

    lg = sub.add_parser("ledger",
                       help="账仓健康读数：脏件分类 / 已跟踪却不在盘的件 / 判词（D11）",
                       parents=[common])
    lg.add_argument("--check", action="store_true", help="只判词：RED 退出 1（pre-commit/doctor 用）")
    lg.add_argument("--json-out", default=None, help="落盘 json（默认不写）")
    lg.add_argument("--list-missing", action="store_true", help="逐件列出已跟踪却不在盘的件")
    lg.add_argument("--growth", action="store_true", help="近 N 天新增件按二级目录聚类（D13）")
    lg.add_argument("--days", type=int, default=7, help="growth 窗口天数（默认 7）")
    lg.add_argument("--top", type=int, default=12, help="growth 只列前 N 个目录")
    lg.set_defaults(func=cmd_ledger)

    fz = sub.add_parser("freeze",
                        help="冻结名单体检：缺项率判失真 / --prune 删已失效条目（D12）",
                        parents=[common])
    fz.add_argument("--check", action="store_true", help="只报数与失真判词（缺项率 >80%% 红、>50%% 黄）")
    fz.add_argument("--prune", action="store_true", help="删失效条目（默认 dry-run）")
    fz.add_argument("--write", action="store_true", help="配合 --prune：真改 baseline 文件")
    fz.add_argument("--json-out", default=None, help="三份名单读数落盘 json")
    fz.set_defaults(func=cmd_freeze)

    tl2 = sub.add_parser("tools",
                         help="脚本登记（规则 17 执行端）：增量未收编清单 / --register 先验入口再写名单",
                         parents=[common])
    tl2.add_argument("--register", default=None, metavar="STEM",
                     help="登记 _rigcheck/<STEM>.py；没入口默认拒绝")
    tl2.add_argument("--freeze", action="store_true",
                     help="没入口但确属一次性/直跑件：写进 scripts_root_added.txt 旁路名单")
    tl2.add_argument("--why", default="", help="--freeze 必须给理由（写进审计行）")
    tl2.add_argument("--tree", action="store_true",
                     help="按职能族列出全部脚本（默认给族×件数×样例；配 --family 展开一族）")
    tl2.add_argument("--family", default="", help="配合 --tree：只列这一族（族名见 --tree 表）")
    tl2.add_argument("--draft", action="store_true",
                     help="给全部未收编脚本生成 TOOLS 台账草稿（purpose 取 docstring 首句，只读）")
    tl2.set_defaults(func=cmd_tools)


def _parse_render(sub, common):
    """render —— 9 个命令的声明（从 build_parser 按域切出，纯搬家）。"""
    ep = sub.add_parser("eyeprobe", help="眼部 UV 岛准入探针：眼睛是独立件还是画在脸贴图上（docs/778）",
                        parents=[common])
    ep.add_argument("path", nargs="?", default=".", help="单个 .glb 文件")
    ep.add_argument("--out", help="机读读数落盘路径（可选）")
    ep.add_argument("--strict", action="store_true", help="EYE_PAINTED_NO_ISLAND 时退出码 2（默认只报告）")
    ep.set_defaults(func=cmd_eyeprobe)

    rs = sub.add_parser("response", help="件×骨响应体检：该动的件动了没有（docs/1067 §六点十二）",
                        parents=[common])
    rs.add_argument("--blend", required=True)
    rs.add_argument("--deg", type=float, default=90.0, help="摆骨角度（默认 90°）")
    rs.add_argument("--rmin", type=float, default=0.5, help="响应率合格线 R = p95 位移/骨弧长")
    rs.add_argument("--anchor-top", type=int, default=2, help="每件取票数前 N 的骨当候选")
    rs.add_argument("--out", help="机读读数落盘（JSON）")
    rs.add_argument("--quiet", action="store_true")
    rs.set_defaults(func=cmd_response)

    w = sub.add_parser("where", help="指定骨/轴/角度，定位最坏的边", parents=[common])
    w.add_argument("--blend", required=True)
    w.add_argument("--bone", default="chest")
    w.add_argument("--axis", default="X")
    w.add_argument("--deg", type=float, default=15.0)
    w.add_argument("--top", type=int, default=6)
    w.add_argument("--out", help="机读读数落盘路径（可选）")
    w.add_argument("--pure-weights", dest="pure_weights", action="store_true",
                   help="静音约束只量权重（约束驱动的 DEF 骨摆不动时用，docs/762）")
    w.add_argument("--via-controls", dest="via_controls", action="store_true",
                   help="摆驱动控制骨（DEF-x → x_fk，必要时切 IK_FK=1），交付姿态口径（docs/762）")
    w.set_defaults(func=cmd_where)

    cs = sub.add_parser("controls", help="控制骨口径形变复测：摆驱动骨跑整轮姿态（docs/763）",
                        parents=[common])
    cs.add_argument("--blend", required=True)
    cs.add_argument("--out", required=True, help="机读读数落盘（JSON）")
    cs.add_argument("--deg", type=float, default=45.0)
    cs.add_argument("--bones", default="", help="只测这些骨（逗号分隔子串）")
    cs.add_argument("--top", type=int, default=8)
    cs.set_defaults(func=cmd_controls)

    pb = sub.add_parser("playback", help="动作播后体检：腿/臂/脚摆 + IK_FK/slot 修复（docs/764）",
                        parents=[common])
    pb.add_argument("--blend", required=True)
    pb.add_argument("--clip", default="idle,walk_cycle", help="逗号分隔的 action 子串")
    pb.add_argument("--out", default=None, help="机读读数落盘（JSON）")
    pb.add_argument("--fix", action="store_true", help="IK_FK→1.0 + slot 改名")
    pb.add_argument("--write", default=None, help="--fix 的另存路径（必须显式给，不原地覆盖）")
    pb.add_argument("--strict", action="store_true", help="有非 PLAYS 的 clip ⇒ 退出码 3")
    pb.set_defaults(func=cmd_playback)

    ed = sub.add_parser("eyediag", help="眼部闭合件诊断：深度/骨通道/标注图（docs/842）",
                        parents=[common])
    ed.add_argument("--blend", default="", help="读 .blend（--selftest 时可空）")
    ed.add_argument("--head", default="")
    ed.add_argument("--parts", default="")
    ed.add_argument("--armature", default="")
    ed.add_argument("--pose-deg", dest="pose_deg", type=float, default=20.0)
    ed.add_argument("--shift-mm", dest="shift_mm", type=float, default=4.5)
    ed.add_argument("--ortho", type=float, default=0.28)
    ed.add_argument("--res", default="1024x1024", help="12-07 统一单帧 1024²")
    ed.add_argument("--z", type=float, default=0.895)
    ed.add_argument("--out", default=None, help="读数 json 路径")
    ed.add_argument("--sheet", default=None, help="标注图路径（给了才渲+画）")
    ed.add_argument("--sweep", default="-3,-1.5,0,1.5,3,4.5,6", help="逐档行程渲染（mm，逗号分隔）")
    ed.add_argument("--selftest", action="store_true")
    ed.set_defaults(func=cmd_eyediag)

    sh = sub.add_parser("shots", help="标准验收三视图：正交 front/side/back + 三联拼图 → reports/shots_*；同址落 <stem>_facing.json（逐件正面轴，供 UV 热区投影选平面）。三档：默认 EEVEE / --fast 灰模 / --cel 迭代预览",
                        parents=[common])
    sh.add_argument("--glb", default="")
    sh.add_argument("--obj", default="")
    sh.add_argument("--blend", default="")
    sh.add_argument("--outdir", default="", help="默认 _rigcheck/reports/shots/<文件名>/（--cel 落 shots_cel_<文件名>/）")
    sh.add_argument("--size", type=int, default=1024)
    sh.add_argument("--fast", action="store_true",
                    help="Workbench 灰模（结构目检约 5s；观感/贴图裁定仍用 EEVEE）")
    sh.add_argument("--cel", action="store_true",
                    help="cel 迭代预览（四阶硬色阶+rim；不判验收，manifest acceptance=false，整体跳过 view_selfcheck）")
    sh.add_argument("--cel-hair", action="store_true",
                    help="cel 额外开 hair 三件套（Z 渐变/竖丝/天使环）；默认关")
    sh.add_argument("--diff-prev", default="",
                    help="与上次同结构截图目录逐张比（改前=上次、改后=本次）：打印读数并落 shotdiff.json + diff/ 红图")
    sh.add_argument("--baseline-store", default=None, help="baseline_edges.json（C2 同帧边缘记录）")
    sh.add_argument("--asset-id", default=None, help="基线库资产键（默认 outdir 名）")
    sh.add_argument("--env-hash", default=None, help="环境指纹（baseline-store 必填）")
    sh.add_argument("--pose-mode", choices=["as-saved", "rest"], default="as-saved",
                    help="as-saved=源文件当前动作/帧；rest=临时切骨架 REST（不改源件）")
    sh.add_argument("--front-axis", default="",
                    help="人工正面轴覆盖（+X/-X/+Y/-Y 或 [x,y,z]）；只走 legacy，落 <stem>_facing.json 后可在后续运行复用")
    sh.set_defaults(func=cmd_shots)

    ov = sub.add_parser("overlay", help="设定图正视图叠模型正视图：轮廓 IoU/分带/长宽比 + 反自欺对照（辅助尺子，不进闸门）",
                        parents=[common])
    ov.add_argument("--glb", default="", help="模型文件（交付 GLB 或白模 OBJ；不给就用 --asset 的当前指针件）")
    ov.add_argument("--view", default="front", choices=["front", "back"],
                    help="对照视角：front=立绘正面（默认）；back=白模背板对照，需 --ref 配 views/back.png（docs/223）")
    ov.add_argument("--front", default="", choices=["", "+X", "-X", "+Y", "-Y"],
                    help="手工登记模型正面轴（白模几何判据低置信时的入口；按生成线成族，docs/184）")
    ov.add_argument("--asset", default="", help="资产目录或 asset.json → 自动取当前指针件")
    ov.add_argument("--ref", default="", help="单张竖版立绘/设定图 PNG（不给就取 asset.json 的 refs.character_art）")
    ov.add_argument("--outfit", default="",
                    help="多服饰资产：取 refs.outfits.<服装>.character_art 作基准（单资产/单件模式）")
    ov.add_argument("--all", action="store_true",
                    help="全树刷一遍：登记了基准立绘的件都重测，并标出读数已过期的")
    ov.add_argument("--check", action="store_true",
                    help="只查新鲜度（不渲）：现有读数是否还作废（交付件/立绘/工具换没换）")
    ov.add_argument("--outdir", default="", help="默认 _rigcheck/reports/")
    ov.set_defaults(func=cmd_overlay)

    sv = sub.add_parser("serve", help="启动资产控制台（defect_viewer，本机回环）", parents=[common])
    sv.add_argument("--port", type=int, default=8123)
    sv.add_argument("--log", default=None,
                    help="操作日记落盘路径（155）；默认 reports/serve.log，传 none 关闭")
    sv.set_defaults(func=cmd_serve)


def _parse_misc(sub, common):
    """misc —— 11 个命令的声明（从 build_parser 按域切出，纯搬家）。"""
    g = sub.add_parser("hooks", help="六仓 pre-commit 闸体检：进库≠生效（--fix 设 core.hooksPath）",
                       parents=[common])
    g.add_argument("--root", default="", help="六仓共同的父目录，默认工具仓上一级")
    g.add_argument("--fix", action="store_true", help="把 hooksPath 设成 .githooks 并补执行位，修完重读")
    g.add_argument("--out", default="", help="读数落 JSON")
    g.set_defaults(func=cmd_hooks)

    up = sub.add_parser("unpack", help="meshopt/draco 压缩 glb → 纯字节可读 glb（下游渲染器与探针前置）",
                        parents=[common])
    up.add_argument("path", nargs="?", default=".", help="单个 .glb 文件")
    up.add_argument("--out", default=None, help="输出路径（默认 <stem>_plain.glb）")
    up.set_defaults(func=cmd_unpack)

    rt = sub.add_parser("route", help="裙骨级联读数诊断：failure_class → 推荐/禁走路线（不开 Blender）",
                        parents=[common])
    rt.add_argument("cascade", help="skirt_cascade_probe.py 输出的 JSON")
    rt.add_argument("--leaves", type=int, default=3, help="当前裙骨层数（默认 3）")
    rt.add_argument("--out", help="机读读数落盘路径（可选）")
    rt.set_defaults(func=cmd_route)

    s = sub.add_parser("status", help="全树状态刷新：阶段指针/版本链/悬空指针/待重生成清单（只读，不开 Blender）",
                       parents=[common])
    s.add_argument("path", nargs="?", default=".", help="资产树根")
    s.add_argument("--layer", choices=["auto", "invar", "full"], default="auto",
                   help="分层：auto=仓根有 .invar-only 即按不变量层（交付件不在本层）；"
                        "invar/full 强制。不变量层只豁免交付指针，生成源丢了照样红")
    s.add_argument("--binding-root", default="",
                   help="绑定件所在的另一个根（分层：资产与交付件物理分居）。"
                        "指针解析追加 <bind>/<指针> 与 <bind>/<资产名>/<指针> 两个候选；"
                        "也可用环境变量 RIGCHECK_BINDING")
    s.add_argument("--json", help="状态 json 输出位置（默认 _rigcheck/reports/status.json）")
    s.set_defaults(func=cmd_status)

    tk = sub.add_parser("task", help="任务卡：现在哪个阶段、卡在哪、下一步跑什么（docs/792）",
                        parents=[common])
    tk.add_argument("asset", nargs="?", default=None, help="资产目录（rigcheck-dist/xxx）")
    tk.add_argument("--all", action="store_true", help="全部资产各出一张")
    tk.set_defaults(func=cmd_task)

    ec = sub.add_parser("entrycheck", help="入口收敛守卫：AGENTS 只许是红线、skill 是操作事实源（docs/1020）",
                        parents=[common])
    ec.set_defaults(func=cmd_entrycheck)

    ar = sub.add_parser("archive", help="归档候选与退役动作：--list 只读，给 stem 才移动（docs/797）",
                        parents=[common])
    ar.add_argument("--list", action="store_true")
    ar.add_argument("stems", nargs="*")
    ar.set_defaults(func=cmd_archive)

    rp = sub.add_parser("raw", help="通用启动器：按 TOOLS 台账跑「没有独立子命令」的直跑件（docs/804）",
                        parents=[common])
    rp.add_argument("tool", help="TOOLS 里的名字（如 bone_extent / part_peek）")
    rp.add_argument("--blend", default=None, help="blender_file 类的场景文件（blender_script 可省）")
    rp.add_argument("rest", nargs=argparse.REMAINDER, help="`--` 之后的参数原样透传")
    rp.set_defaults(func=cmd_raw)

    lp = sub.add_parser("relink", help="账 vs 盘：asset.json 的 glb 缺失时，报能否从 .blend 重导（docs/806）",
                        parents=[common])
    lp.add_argument("--write", action="store_true", help="真重导（默认只报；不自动改 asset.json）")
    lp.add_argument("--strict", action="store_true", help="有不可重导项时 rc=1（默认只读恒 0）")
    lp.add_argument("--out-dir", default="/tmp/relink_out",
                    help="--write 的三段链产物落点（默认 /tmp/relink_out，不动资产）")
    lp.add_argument("--inplace", action="store_true",
                    help="落回账里 files.glb 指的真实路径（默认落 --out-dir）")
    lp.add_argument("--stamp", action="store_true",
                    help="用盘上现有 GLB 更新账里 glb_sha/glb_mb/sha_src（备份 .bak）")
    lp.set_defaults(func=cmd_relink)

    gi = sub.add_parser("genintake",
                        help="生成批登记一次过（705）：zip/模型 → 规范改名入库 → 逐件体检+两两Δ → 刷 status/变体页 → 出可贴 `说明.md` 的表（119 §五）",
                        parents=[common])
    gi.add_argument("asset", help="资产目录名（仓库根下）")
    gi.add_argument("--zip", dest="zips", nargs="+", required=True,
                    help="下载包/模型文件/目录/通配，可多个（121：包名会骗人，按扩展名重命名；"
                         "FBX 为权威源，入库自动转焊后 OBJ，docs/714）")
    gi.add_argument("--dst", default=None, help="入库子目录（默认 生成源（tripo3d-p2）/智能网格）")
    gi.add_argument("--force", action="store_true", help="允许覆盖同名异内容件")
    gi.add_argument("--root", default=str(default_asset_root()),
                    help="资产根（默认自动探测资源区 rigcheck-assets：嵌套 B / 平级 A 都认；"
                         "生成源放错仓会被落点自检拦下，显式传则覆盖，docs/740）")
    gi.set_defaults(func=cmd_genintake)

    it = sub.add_parser("intake",
                        help="下载目录进门分析（122）：散件/zip 待认领时快速层；已知资产+批变体走 genintake",
                        parents=[common])
    it.add_argument("--dir", default=None, help="监听目录（默认 ~/Downloads）")
    it.add_argument("--file", default=None, help="只分析这一个文件/zip")
    it.add_argument("--state", default=None, help="增量状态 JSON（默认 reports/intake_state.json）")
    it.add_argument("--loop", type=int, default=0, metavar="SEC", help="常驻轮询秒数（与 cron 二选一）")
    it.set_defaults(func=cmd_intake)

def _entry_guide() -> str:
    """裸跑 `rigcheck`（不带子命令）时给的分流。100+ 子命令是给本项目内部的，
    外部用户只需要知道「我手上这个文件该跑哪条」——所以按**文件类型**分，
    不按「阶段」分：阶段是黑话，文件类型是用户攥在手里的东西。
    """
    return "\n".join([
        "rigcheck —— AI 生成模型绑骨前/出库前的排雷工具",
        "",
        "你手上是什么文件、到哪一步了，就跑哪条：",
        "  还没绑的白模（.obj / 生成件 .glb）        →  rigcheck s3gate 模型.obj",
        "  有骨架、还没绑皮（想先验骨架摆位对不对）  →  rigcheck prebind 模型.blend",
        "  已经绑好皮、要导进引擎                    →  rigcheck quickcheck 模型.glb --target quest",
        "",
        "先拿样例试（不用自己的模型）：",
        "  rigcheck quickcheck _rigcheck/fixtures/demo/demo_bad_rig.glb --target quest",
        "",
        "全部子命令（100+，多为项目内部用）：rigcheck -h",
        "各条判据到底在查什么：README「30 秒试一下」",
    ])


def main(argv=None) -> int:
    ensure_utf8_stdio()  # GBK 控制台重定向时防 ✓/✅/→ 崩溃（run.py + 进程内 docgen/flowcheck 全覆盖）
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        # 裸跑不报 usage error：那等于把人推到 100 个命令前面自己猜。
        print(_entry_guide())
        return 0
    if argv and argv[0] == "raw":
        if len(argv) > 1 and argv[1] in ("-h", "--help"):
            pass   # 帮助交给下面 parser
        else:
            return cmd_raw_cli(argv[1:])

    ap = build_parser()
    a = ap.parse_args(argv)

    # 首次运行引导（ADR-009 §二十.225）：core.hooksPath 是本地配置、不进 git，新克隆上"hook 已提交"
    # 等于不存在。只在有 FAIL 态仓时打一行，全 OK 时零输出；设 RIGCHECK_NO_NUDGE=1 可关。
    if getattr(a, "cmd", "") != "hooks" and os.environ.get("RIGCHECK_NO_NUDGE") != "1":
        try:
            import hooks_guard as _hg
            _bad = _hg.nudge(str(ROOT))
        except Exception:                    # 引导不许影响主流程
            _bad = []
        if _bad:
            print(f"[hooks] 这些仓的版本化 hook 没生效：{'、'.join(_bad)} → "
                  f"python3 {Path(__file__).name} hooks --fix", file=sys.stderr)
    # 交付熔断：同一资产 + 同一范围 + 同一份 run.py + 连续 3 次同退出码 → 第 4 次启动前就拒绝。
    # deliver 一次约 5 分钟，红了顺手「再跑一次看看」是最大的时间黑洞；代码没变，结果不会变。
    # 拒绝本身不计数（否则熔断会自我续期，永远解不开）。RIGCHECK_NO_FUSE=1 整条关掉。
    # **范围必须进键**：`--to gate`（rc=0）若与全链共用计数，一次半程成功就把全链的失败清了。
    if getattr(a, "cmd", "") == "deliver" and getattr(a, "asset", ""):
        import deliver_fuse as _fuse
        _chash = _fuse.code_hash(Path(__file__).resolve())
        _scope = _fuse_scope(a)
        _ok, _n = _fuse.check(ROOT, a.asset, _chash, _scope)
        if not _ok:
            _die(_fuse.explain(a.asset, _n, _chash, _scope))
        try:
            _rc = a.func(a)
        except SystemExit as _e:
            _fuse.record(ROOT, a.asset, _chash,
                         _e.code if isinstance(_e.code, int) else 2, _scope)
            raise
        _fuse.record(ROOT, a.asset, _chash, _rc, _scope)
        return _rc
    return a.func(a)


def _fuse_scope(a) -> str:
    """熔断的键里那个「范围」分量。静默解析（非法值由 argparse choices 早已拦下，
    这里给默认值只为不重复打印同一条错误）。"""
    def _i(v, d: int) -> int:
        s = str(v or "").strip().lower()
        return DELIVER_STEPS.index(s) if s in DELIVER_STEPS else d

    lo = _i(getattr(a, "from_step", ""), 0)
    hi = _i(getattr(a, "to_step", ""), len(DELIVER_STEPS) - 1)
    if lo == 0 and hi == len(DELIVER_STEPS) - 1:
        return "full"
    return f"{DELIVER_STEPS[lo]}..{DELIVER_STEPS[hi]}"


if __name__ == "__main__":
    raise SystemExit(main())
