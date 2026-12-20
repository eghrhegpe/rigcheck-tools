# -*- coding: utf-8 -*-
"""shot.py — 截图栈唯一入口（T6 vertical slice）

    python3 _rigcheck/shot.py list  [--asset 子串]
    python3 _rigcheck/shot.py assets [--root reports/shots] [--json out.json]
    python3 _rigcheck/shot.py render --asset 子串 [--spec name] [--size 512] [--only front]
    python3 _rigcheck/shot.py audit [目录 | --root reports/shots] [--json out.json]
    python3 _rigcheck/shot.py selftest

入口税归零的机械断言：`--asset` 是唯一必填；`--spec` 永远可选（默认 None）。
spec 按资产自动发现，人不需要记 spec 文件名。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/viewer)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import append_jsonl, read_json, read_jsonl, write_json, run_capture, git_argv  # noqa: E402
from infrastructure.registry.blender_path import blender_argv  # noqa: E402
from paths_hash import SHOTS_SPEC_REL, reports_root, REPO_ROOT  # noqa: E402  报告根唯一事实源
import riglib

import argparse
import os
import subprocess
import sys
from pathlib import Path

import yaml

HERE = TOOL_REPO_ROOT
ROOT = REPO_ROOT
SPECS = HERE / "shots" / "specs"
ENGINE = HERE / "shot" / "shot_engine.py"   # 2026-12-13：引擎已进 shot/ 族目录


def specs() -> list[dict]:
    rows = []
    if not SPECS.exists():
        return rows
    for p in sorted(SPECS.rglob("*.yaml")):
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        data["_path"] = p
        rows.append(data)
    return rows


def match(asset: str) -> list[dict]:
    return [s for s in specs() if asset in str(s.get("asset", "")) or asset in str(s.get("name", ""))]


blender = riglib.blender_bin


def engine_sha() -> str:
    """CAS 的 engine_ver 三元组之一：引擎代码 git sha（不在仓里时记 unknown）。"""
    try:
        p = run_capture(git_argv(str(HERE), "rev-parse", "--short", "HEAD"), timeout=5)
        return p.stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def registry() -> dict:
    path = SPECS.parent / "front_axis_registry.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def resolve_front_axis(spec: dict) -> str:
    """朝向只从登记表来；spec 手写的值必须与表一致，否则报错（不落到默认）。"""
    reg = registry()
    asset = str(spec.get("asset", ""))
    declared = str(spec.get("front_axis", "") or "").strip()
    resolved = (reg.get("assets") or {}).get(asset)
    if not resolved:
        resolved = (reg.get("series") or {}).get(asset.split("-")[0])
    if not resolved:
        raise SystemExit(f"FRONT_AXIS_UNREGISTERED {asset}：先在 shots/front_axis_registry.yaml 登记"
                         f"（实测 FACING 后再写，别默认）")
    if declared and declared != resolved:
        raise SystemExit(f"FRONT_AXIS_CONFLICT {asset}：spec={declared} registry={resolved}")
    return str(resolved)


def cmd_list(a) -> int:
    rows = match(a.asset) if a.asset else specs()
    if not rows:
        print("没有匹配的 spec")
        return 2
    for s in rows:
        print(f"{s.get('name', '?'):<24} {str(s.get('asset', '')):<28} "
              f"views={','.join(s.get('views', []))} {s.get('shading', 'gray')}")
    return 0


def resolve_outdir(outdir) -> str:
    """相对 outdir 一律按**仓库根**解析——与 shot_engine.py 的口径一致（它也是 parent.parent）。

    为什么必须单源：引擎把 `reports/x` 落到仓库根，而 run.py 的自检/清单按 cwd（_rigcheck）
    写 → 同一逻辑路径裂成两个物理目录，图在一处、selfcheck 在另一处，count_views 还数 0。
    这是 source_key 的目录版本：计数与产物必须落在同一个 `realpath` 上。
    """
    if not outdir:
        return ""
    p = Path(outdir)
    if not p.is_absolute():
        p = ROOT / p
    return str(p.resolve())


def spec_argv(s, outdir="", size=0, only="") -> list:
    """把一条 spec 落成 runtime json 并组出**完整命令**（cmd_render 与 run.py 共用）。

    单源的意义：cmd_shots 切换后走的必须是同一条命令，否则「探针 A 通过」不代表
    cmd_shots 的参数拼接也对（render_token 只看入口名，参数拼错不会报错）。
    """
    clean = {k: v for k, v in s.items() if not k.startswith("_")}
    clean["front_axis"] = resolve_front_axis(s)              # 资产属性，解析后落 runtime
    clean["_engine_sha"] = engine_sha()
    tmp = reports_root() / "specs_runtime" / f"{s['name']}.json"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    write_json(tmp, clean, indent=1)
    argv = blender_argv(blender(), str(ENGINE), str(tmp), factory_startup=True, exit_code="2")
    if size:
        argv += ["--size", str(size)]
    if outdir:
        argv += ["--outdir", resolve_outdir(outdir)]
    if only:
        argv += ["--only", only]
    return argv


def render_specs(rows, outdir="", size=0, only="", quiet=False) -> tuple:
    """逐条跑 spec 引擎；返回 (rc, 最后一条 argv)。**不记账**——记账归调用点，token 由 argv 反推。"""
    rc, last = 0, []
    for s in rows:
        argv = spec_argv(s, outdir, size, only)
        last = argv
        if not quiet:
            print(f"render {s['name']} …")
        p = run_capture(argv, errors="replace")
        tail = [ln for ln in (p.stdout or "").splitlines() if ln.startswith(("SHOT_OK", "Error", "Traceback"))]
        if tail:
            print("\n".join(tail[-4:]))
        elif p.returncode:
            print((p.stderr or "")[-400:])
        rc = rc or p.returncode
    return rc, last


def _spec_outdir(s, outdir="") -> str:
    """这一条 spec 的**实际落图目录**：显式 --outdir 优先，否则用 spec 的 output。

    单源：引擎（shot_engine.py）按 `spec["output"] or reports/shots_spec` 落盘，且相对
    路径按仓库根解析。记账若只看 `--outdir`，默认调用就会数到一个空目录 → views_emitted=0
    → covered 恒 False，图明明渲了却不进台账。这里与引擎保持同一口径。
    """
    if outdir:
        return resolve_outdir(outdir)
    out = s.get("output") or SHOTS_SPEC_REL
    p = Path(out)
    return str((p if p.is_absolute() else ROOT / p).resolve())


def cmd_render(a) -> int:
    """只走 spec 引擎，**不 fallback 到 legacy**：无 spec → 报错退出；渲染失败 → 不记台账行。

    `rendered_by` 由 argv 反推（render_token），不是调用点写死。
    """
    rows = match(a.asset) if a.asset else specs()
    if a.spec:
        rows = [s for s in rows if s.get("name") == a.spec] or \
               [s for s in specs() if s.get("name") == a.spec]
    if not rows:
        print(f"没有匹配的 spec：asset={a.asset!r} spec={a.spec!r}")
        return 2
    rc = 0
    for s in rows:
        od = Path(_spec_outdir(s, a.outdir))
        one_rc, argv = render_specs([s], a.outdir, a.size, a.only)
        rc = rc or one_rc
        if one_rc == 0:
            try:
                record_hit(s.get("source", ""), mode="spec", outdir=str(od),
                           tag="shot_render", grid=False,
                           sidecar=(od / "pose_sidecar.json").exists(),
                           rendered_by=render_token(argv))
            except Exception as _e:
                print(f"SPEC_HIT_SKIP {_e}")
    return rc


def cmd_selftest(a) -> int:
    """三条机械断言：入口税、朝向可解析、朝向不二写。"""
    args = [x.dest for x in CONF_RENDER_ACTIONS if x.required]
    bad = [n for n in args if "spec" in n and n not in ("asset",)]
    print(f"必填参数：{args}")
    rc = 0
    if bad:
        print(f"ENTRY_TAX_FAIL 必填里出现 spec 相关参数：{bad}")
        rc = 1
    else:
        print("ENTRY_TAX_PASS（spec 自动发现；--spec 仅作单镜头覆盖）")

    unresolved, conflict = [], []
    for s in specs():
        declared = str(s.get("front_axis", "") or "").strip()
        try:
            resolved = resolve_front_axis(s)
        except SystemExit as e:
            unresolved.append(f"{s.get('name')}: {e}")
            continue
        if declared and declared != resolved:
            conflict.append(str(s.get("name")))
    if unresolved:
        print("FRONT_AXIS_UNREGISTERED " + "；".join(unresolved))
        rc = 1
    else:
        print(f"FRONT_AXIS_PASS（{len(specs())} 份 spec 全部可从 registry 解析）")
    if conflict:
        print(f"FRONT_AXIS_CONFLICT {'；'.join(conflict)}")
        rc = 1
    return rc


def covering(source: str) -> list[dict]:
    """哪些 spec 覆盖这个源文件（按 spec 的 source 字段判，不看文件名相似度）。

    退役判据要的是「旧脚本今天还有几次调用」，所以匹配必须严：源路径不同就不是同一件活。
    """
    src = str(source).replace("\\", "/")
    out = []
    for sp in specs():
        want = str(sp.get("source", "")).replace("\\", "/")
        if not want:
            continue
        if src.endswith(want) or want.endswith(src):
            out.append(sp)
    return out


def render_token(argv) -> str:
    """从**实际命令**反推这条渲染是谁执行的：`spec` / `legacy` / `""`（判不出）。

    rendered_by 若由调用点写死，就等于把「意图」当证据（A4 只能抓篡改，抓不到写错）。
    这里改成看 argv 里到底挂了哪个入口：`shot_engine.py` → spec，`shot_turnaround.py` → legacy。
    """
    names = [Path(x).name for x in argv if isinstance(x, str)]
    is_spec = any(n == "shot_engine.py" for n in names)
    is_legacy = any("shot_turnaround" in n for n in names)
    if is_spec and is_legacy:
        return "mixed"          # 两个入口同时挂：路径有歧义，必须拒绝记账，不能记成「无信息」
    if is_spec:
        return "spec"
    if is_legacy:
        return "legacy"
    return ""                   # 只有「确实没有路径信息」（旧行/干查）才给空


CURRENT_EPOCH = "e3"      # e3 = legacy _grid 退役；full 改看 sidecar，不再看 grid
EPOCH_NOTE = ("e1 = spec 接管期（无 grid、无 sidecar）；e2 = tools/viewer/sheet.py spec 模式；e3 = grid 退役，full=sidecar")


def primary_spec_of(hits):
    """选择规则的实现本体：方向数最多者胜，同分按名字稳定排序。"""
    if not hits:
        return None
    return sorted(hits, key=lambda s: (-len(s.get("views") or []), str(s.get("name"))))[0]


def primary_spec(source: str):
    """一次活只选**一条** spec：方向数最多者胜，同分按名字稳定排序，命中即停。

    为什么必须一条：`covering` 对丛雨同时命中四向(`four_view_gray`)与三向
    (`three_view_gray`)，切换后一次 `cmd_shots` 渲 7 张图、记一行 views=4/4 —— 那一行
    的语义是「四个方向齐」，实际执行了两次 spec。现在两 spec 输出同目录同名（front/
    right/back 互相覆盖）只是**文件名覆盖的运气**；一旦输出按 spec 名分目录，
    `count_views` 该数哪个目录就没有答案了。

    选择规则必须与渲染走同一个函数：`cmd_shots` 与 `shot.py render --asset` 都调它，
    否则一条活的两条入口会各渲各的。四向优先、三向兜底，就是「选多的、按名字定序」。
    """
    return primary_spec_of(covering(source))


def source_key(source: str) -> str:
    """资产身份：同一件资产用相对路径/绝对路径调用时必须是**同一个 key**。

    为什么必须有：`per_asset` 是按 source 字符串去重的。`cmd_shots --glb ../rigcheck-dist/x.glb`
    与 `shot.py render --asset x`（内部 source 是 `rigcheck-dist/x.glb`）会写成两个不同字符串，
    「接管资产 2」就会把同一件资产数成两件——这是「19A+1B」漏洞的路径版本。
    解析顺序：原样 → 仓库根(ROOT) → _rigcheck 内；取第一个存在的，realpath 归一。
    解析不到就退回原字符串（不猜）。
    """
    raw = str(source)
    for base in (Path("."), ROOT, HERE):
        cand = (base / raw) if not Path(raw).is_absolute() else Path(raw)
        try:
            if cand.exists():
                return os.path.realpath(str(cand))
        except OSError:
            pass
    return raw


def expected_views(source: str) -> list:
    """这件资产的 spec 声明的方向集（用于判「四个方向是否都产出」）。"""
    return sorted({v for s in covering(source) for v in (s.get("views") or [])})


def count_views(outdir: str, views) -> int:
    """outdir 里实际产出的方向数：按 `*_<view>.png` 统计，缺一个就少一个。

    路径先按仓库根归一（resolve_outdir），否则相对 outdir 会数到空目录 → covered 永远 0。
    

    为什么不能用 returncode：引擎返回 0 不代表四个方向都写出来了（某向超时被吞、
    相机参数异常静默跳过都可能是 0）。这是「命令跑完了」和「这活被完整接管」的差别，
    和当初 covering() 只回答「有没有 spec」是同一类错误。
    """
    d = Path(resolve_outdir(outdir) or "")
    if not d.exists():
        return 0
    names = {p.name for p in d.glob("*.png")}
    return sum(1 for v in views if any(n.endswith(f"_{v}.png") for n in names))


def record_hit(source: str, mode: str = "", outdir: str = "", tag: str = "",
               grid: bool | None = None, rendered_by: str = "",
               views_emitted: int | None = None, phase: str = "post-switch",
               epoch: str = "", sidecar: bool | None = None) -> dict:
    """把「这次调用是谁执行的、有没有 spec 接管」记一行（追加写，机器可数）。

    `covered` 的定义是**「被 spec 渲染完整接管」**：不是「跑成功了」，不是「这资产有 spec」，
    也不是「引擎返回 0」（某向超时被吞照样返回 0）：
    - `spec_hit` = 这个 source 有没有 spec 覆盖（资产属性）；
    - `rendered_by` = 这一行是谁渲的：`spec`（shot.py render）/ `legacy`（cmd_shots 旧脚本）
      / `query`（cover 干查，没渲图）/ 空（旧行，未标）。
    - `views_emitted` = outdir 里实际产出的方向数（按 `*_<view>.png` 数）；
    - `covered = spec_hit and rendered_by == "spec" and views_emitted == views_expect > 0`。

    `epoch`：攒量期不是静止的。件集（sidecar）、spec 定义、引擎参数、判据语义
    任一变更，都要在**同一提交**里改 `CURRENT_EPOCH` 并开新 epoch，否则旧口径的行
    会混进新口径的“全功能覆盖”。e3 起 legacy `_grid` 退役，`full` 不再看 grid，
    改看 `sidecar_emitted`（四向 + 相机/姿势指纹）；`grid_emitted` 只保留为历史字段。

    - **四项可跨代合并**：总次数、每资产下限、活跃日、跨度——它们衡量的是「接管能力」；
    - **evidence_ratio 只按当前 epoch（`CURRENT_EPOCH`）的 covered 算分母**，避免旧代
      的缺 sidecar 行稀释当前代；
    - e3 之后 `full = covered 且 sidecar_emitted=true`，不再把 grid 缺失当引擎不完整。

    2026-12-08 实测：改造前 `covered = bool(hits)`，等于把「有 spec」写成「被 spec 接管」，
    legacy 跑一次就 covered=true —— 这一列会被 legacy 自己灌满。旧 4 行没有 `rendered_by`，
    按新定义全部是 unmarked，不计 covered（provisional，cost 4 行，不心疼）。
    """
    hits = covering(source)          # 唯一「source → spec」判定（选择用 primary_spec）
    spec_hit = bool(hits)
    if rendered_by == "mixed":
        raise ValueError("rendered_by=mixed：同一次执行挂了两个渲染入口，路径有歧义，拒绝记账")
    by = rendered_by if rendered_by in ("spec", "legacy", "query") else ""
    views = sorted({v for sk in hits for v in (sk.get("views") or [])})
    expect = len(views)
    emitted = count_views(outdir, views) if views_emitted is None else int(views_emitted)
    # covered 三重条件：被 spec 渲染 **且** 声明的方向全部产出。returncode=0 不等于方向齐。
    covered = bool(spec_hit and by == "spec" and expect > 0 and emitted >= expect)
    row = {"ts": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
           "source": str(source), "source_key": source_key(source),
           "mode": mode, "outdir": str(outdir), "tag": tag, "phase": phase,
           "epoch": epoch or CURRENT_EPOCH,
           "spec_hit": spec_hit, "rendered_by": by,
           "views_expect": expect, "views_emitted": emitted,
           "covered": covered,
           "specs": [sk.get("name") for sk in hits],
           "grid_emitted": grid,          # 全功能与否：None=未知（旧行/未测）
           "sidecar_emitted": sidecar,    # 姿势/相机指纹：缺它 view_selfcheck 会 UNTESTED
           "views": views}
    path = Path(os.environ.get("RIGCHECK_SPEC_HITS") or (reports_root() / "shot_spec_hits.jsonl"))
    append_jsonl(path, row)
    return row


def cmd_cover(a) -> int:
    row = record_hit(a.source, a.mode, a.outdir, a.tag, rendered_by="query")
    print(("COVERED " if row["covered"] else "BARE ") + f"{row['source']} specs={row['specs']}")
    return 0 if row["covered"] else 3


def hits_summary(min_runs: int = 20, min_each: int = 5, min_days: int = 7,
                 evidence_ratio: float = 0.9, min_active_days: int = 0,
                 allow_cross_epoch: bool = True) -> dict:
    """退役判据（2026-12-08 评审后定稿，A 方案）：**covered 涨、full 单独统计**，避免死锁。

    原式把 `valid` 定义成「covered 且出了 grid」，而 spec 引擎当前**不出 grid**（要等
    tools/viewer/sheet.py spec 模式接上）——那样 spec 路径的 covered 永远进不了 valid，只有 legacy
    能产生 valid，而 valid≥20 又是退役 legacy 的前提，就成了「先得用 legacy 攒够次数
    才能退役 legacy」的循环。实测自检那一行 `valid=1` 也确实来自 legacy（cmd_shots →
    shot_turnaround，grid 是它产出的），不能当 spec 接管的证据。

    现口径：
    - `covered`（按 tag/资产/跨度统计）= 有 spec 接管且路径正确，**不含** grid 要求；
    - `full` = covered 且 `sidecar_emitted=true`，单独成列；
    - 退役要求 covered 四项达标 **且** `full/covered ≥ evidence_ratio`（默认 90%）。
      sidecar 缺失的 covered 行会让这个比例起不来，缺口在 `reasons` 里显式报出来。
    """
    path = Path(os.environ.get("RIGCHECK_SPEC_HITS") or (reports_root() / "shot_spec_hits.jsonl"))
    rows = []
    if path.exists():
        rows = read_jsonl(path, skip_bad=True)  # 坏行不挡统计
    by = {}
    for r in rows:
        tag = r.get("tag") or "-"
        e = by.setdefault(tag, {"runs": 0, "covered": 0, "bare": 0, "full": 0,
                                "evidence_unknown": 0, "legacy": 0, "unmarked": 0,
                                "partial": 0, "partial_min": None, "rolled_back": 0,
                                "no_sidecar": 0,
                                "spec_hit_runs": 0, "spec_hit_assets": set(),
                                "epochs": {}, "active_days": set(), "full_by_epoch": {},
                                "per_asset": {}, "per_asset_full": {},
                                "first": None, "last": None})
        if r.get("rolled_back") is True:       # 回滚边界内的行：保留证据但不参与任何计数
            e["rolled_back"] = e.get("rolled_back", 0) + 1
            continue
        e["runs"] += 1
        src0 = str(r.get("source_key") or r.get("source", ""))
        if r.get("spec_hit") is True:          # 覆盖面：命中就算，与是否接管无关
            e["spec_hit_runs"] += 1
            e["spec_hit_assets"].add(src0)
        rby = r.get("rendered_by") or ""
        # 以「行内自称 covered」不可信（旧 writer 把 bool(hits) 写成 covered），
        # 这里按**路径证据**重算：只有 rendered_by=="spec" 且渲染成功才算接管。
        if not (r.get("covered") is True and rby == "spec"):
            exp = int(r.get("views_expect") or 0)
            got = int(r.get("views_emitted") or 0)
            if rby == "spec" and exp and got < exp:
                e["partial"] += 1                 # spec 渲了但方向不全：不算接管，也不许藏起来
                e["partial_min"] = got if e["partial_min"] is None else min(e["partial_min"], got)
                continue
            if r.get("spec_hit") is True and rby == "legacy":
                e["legacy"] += 1                  # 有 spec 但旧脚本执行 → 不算接管
            elif r.get("spec_hit") is False:
                e["bare"] += 1                    # 压根没有 spec：这条活仍是纯 legacy
            else:
                e["unmarked"] += 1                # 旧行/干查：路径未标，provisional
            continue
        src = src0
        e["covered"] += 1
        ep = str(r.get("epoch") or "e1")
        e["epochs"][ep] = e["epochs"].get(ep, 0) + 1
        ts0 = str(r.get("ts") or "")
        if ts0:
            e["active_days"].add(ts0[:10])
        e["per_asset"][src] = e["per_asset"].get(src, 0) + 1
        if r.get("sidecar_emitted") is False:
            e["no_sidecar"] += 1                  # 缺 sidecar：C0/C1/C2 未测，不许当 pass
        if r.get("sidecar_emitted") is True:
            e["full"] += 1
            e["full_by_epoch"][ep] = e["full_by_epoch"].get(ep, 0) + 1
            e["per_asset_full"][src] = e["per_asset_full"].get(src, 0) + 1
        else:
            e["evidence_unknown"] += 1            # 缺 sidecar / 旧行无字段，都算「没证据」
        ts = str(r.get("ts") or "")
        if ts:
            e["first"] = min(e["first"] or ts, ts)
            e["last"] = max(e["last"] or ts, ts)
    out = {}
    for tag, e in by.items():
        span, span_status = None, "N/A"
        if e["covered"] >= 2 and e["first"] and e["last"]:
            from datetime import datetime as _dt
            try:
                span = (_dt.fromisoformat(e["last"]) - _dt.fromisoformat(e["first"])).total_seconds() / 86400
                span_status = "ok"
            except ValueError:
                span, span_status = None, "bad_ts"
        # 资产数分两列：spec_hit_assets 只是「有 spec 的覆盖面」，**不是接管证据**；
        # 退役判据只认 covered_assets（rendered_by=="spec" 的行里出现过的资产）。
        covered_assets = len(e["per_asset"])
        ep_max = max(e["epochs"].values()) if e["epochs"] else 0
        ep_name = max(e["epochs"], key=lambda k: e["epochs"][k]) if e["epochs"] else ""
        active_days = len(e["active_days"])
        hit_assets = len(e["spec_hit_assets"])
        assets = covered_assets
        thin = [k for k, v in e["per_asset"].items() if v < min_each]
        cur_cov = e["epochs"].get(CURRENT_EPOCH, 0)
        cur_full = e["full_by_epoch"].get(CURRENT_EPOCH, 0)
        ratio = (cur_full / cur_cov) if cur_cov else 0.0
        reasons = []
        if e["covered"] < min_runs:
            reasons.append("covered %d/%d" % (e["covered"], min_runs))
        if min_active_days and active_days < min_active_days:
            reasons.append("有 covered 的日期 %d 天 < %d 天（首末差挡不住突击）"
                           % (active_days, min_active_days))
        if covered_assets < 2:
            reasons.append("接管资产 %d/2" % covered_assets)
        if thin:
            reasons.append("单资产不足 %d 次：%d 个（%s）"
                           % (min_each, len(thin), ", ".join(os.path.basename(k) for k in thin[:3])))
        if e["covered"] < 2:
            reasons.append("跨度 N/A（covered<2，不可判定——不是「不稳定」）")
        elif span_status != "ok":
            reasons.append("跨度不可算（时间戳解析失败）")
        elif span < min_days:
            reasons.append("跨度 %.1f 天 < %d 天" % (span, min_days))
        if e["partial"]:
            reasons.append("部分成功 %d 行（最少 %d/%d 方向，缺向也写了 covered 是原漏洞）"
                           % (e["partial"], e["partial_min"] or 0,
                              int(max([r.get("views_expect") or 0 for r in rows] or [0]))))
        if hit_assets > covered_assets:
            reasons.append("spec 命中资产 %d / 接管资产 %d（差 %d：命中存在但未接管）"
                           % (hit_assets, covered_assets, hit_assets - covered_assets))
        parts = e["covered"] + e["partial"] + e["legacy"] + e["bare"] + e["unmarked"]
        eq_ok = parts == e["runs"]
        if not eq_ok:
            reasons.append("计数不自洽：covered+partial+legacy+bare+unmarked=%d ≠ runs=%d"
                           % (parts, e["runs"]))
        if e["no_sidecar"]:
            # 有意排除：sidecar 缺的是 C0/C1/C2 三项自检，不属「四向视图接管」。
            # 把它塞进 covered 会让 covered 语义变宽；由 view_selfcheck 在 tools/viewer/sheet.py 接上后单独补测。
            reasons.append("sidecar 缺失 %d/%d（**不参与退役判据**，范围划分：C0/C1/C2 由 view_selfcheck 补测）"
                           % (e["no_sidecar"], e["covered"] or 0))
        if e["rolled_back"]:
            reasons.append("已回滚 %d 行（保留证据，不计 covered）" % e["rolled_back"])
        if e["legacy"]:
            reasons.append("legacy 执行 %d 行（有 spec 却仍走旧脚本，不算接管）" % e["legacy"])
        if e["unmarked"]:
            reasons.append("未标路径 %d 行（旧行/干查，provisional 不计 covered）" % e["unmarked"])
        if ratio < evidence_ratio:
            reasons.append("全功能(evidence) %d/%d=%.0f%%（仅 %s 段）< %.0f%%（缺 sidecar = 相机/姿势证据不完整）"
                           % (cur_full, cur_cov, ratio * 100, CURRENT_EPOCH, evidence_ratio * 100))
        out[tag] = {"runs": e["runs"], "covered": e["covered"], "bare": e["bare"],
                    "full": e["full"], "evidence_unknown": e["evidence_unknown"],
                    "evidence_ratio": round(ratio, 3), "evidence_epoch": CURRENT_EPOCH,
                    "evidence_cov": cur_cov, "evidence_full": cur_full, "assets": assets,
                    "covered_assets": covered_assets, "spec_hit_assets": hit_assets,
                    "spec_hit_runs": e["spec_hit_runs"],
                    "legacy": e["legacy"], "unmarked": e["unmarked"],
                    "partial": e["partial"], "partial_min": e["partial_min"],
                    "rolled_back": e["rolled_back"], "no_sidecar": e["no_sidecar"],
                    "sidecar_missing": e["no_sidecar"], "sidecar_in_gate": False,
                    "epochs": e["epochs"], "epoch_max": ep_name, "epoch_max_n": ep_max,
                    "active_days": active_days,
                    "per_asset": e["per_asset"], "per_asset_full": e["per_asset_full"],
                    "span_days": None if span is None else round(span, 1),
                    "span_status": span_status, "equation_ok": eq_ok,
                    "ready": not reasons, "reasons": reasons}
    return out


def _gap_line(e, a) -> str:
    """把四个阻塞项翻译成「还差多少」，攒量期每次跑完一眼看出该跑哪件资产。"""
    parts = ["总 %d/%d" % (e["covered"], a.min)]
    if e["span_days"] is None:
        parts.append("跨度 N/A（需 ≥2 次）")
    else:
        parts.append("跨度 %.1f/%dd" % (e["span_days"], a.min_days))
    if a.min_active_days:
        parts.append("活跃日 %d/%d" % (e["active_days"], a.min_active_days))
    for src, n in sorted(e["per_asset"].items(), key=lambda kv: kv[1]):
        if n < a.min_each:
            parts.append("%s 差 %d" % (os.path.basename(src).replace(".glb", ""), a.min_each - n))
    if e["covered_assets"] < 2:
        parts.append("接管资产 %d/2" % e["covered_assets"])
    import math
    need = math.ceil(a.evidence_ratio * max(a.min, e["covered"])) if not e["ready"] else 0
    if e["full"] < need:
            parts.append("evidence %d/%d（缺 sidecar）" % (e["evidence_full"], need))
    return " · ".join(parts)


def _load_json(p) -> dict:
    try:
        d = read_json(Path(p))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def asset_rows(root) -> list[dict]:
    """盘点生产目录：一件一行，只读 manifest/contact/sidecar 摘要，不重算几何。

    `list` 只看 spec（还没渲的图），这里看**已落盘的图**——两者互补：
    想知道某件渲没渲、信封齐不齐、QA 过没过，看这张表，不用开 JSON。
    """
    root = Path(root)
    if not root.is_dir():
        return []
    rows = []
    for d in sorted(root.iterdir()):
        if not d.is_dir() or d.is_symlink():
            continue
        sm = _load_json(d / "shot_manifest.json")
        ci = _load_json(d / "contact_index.json")
        rows.append({
            "asset": d.name,
            "views": len(sm.get("views") or {}),
            "view_order": sm.get("view_order") or [],
            "evidence_status": sm.get("evidence_status") or sm.get("status") or "missing",
            "qa_verdict": sm.get("qa_verdict") or "-",
            "sidecar": (d / "pose_sidecar.json").exists(),
            "card": ci.get("schema") or "-",
            "generated": sm.get("generated") or "-",
        })
    return rows


def _reports_path(root: str) -> Path:
    """相对路径按 `_rigcheck/` 解析（reports 就住在这里），绝对路径原样。"""
    p = Path(root)
    return p if p.is_absolute() else (HERE / p)


def _disp_w(s) -> int:
    """显示宽度：中文/全角算 2 列，否则 1。只用于表格对齐。"""
    import unicodedata
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in str(s))


def _pad(s, n: int) -> str:
    return str(s) + " " * max(0, n - _disp_w(s))


def cmd_assets(a) -> int:
    root = _reports_path(a.root) if a.root else (reports_root() / "shots")
    rows = asset_rows(root)
    if not rows:
        print(f"没有资产目录：{root}")
        return 2
    if a.json:
        write_json(Path(a.json), rows, indent=1)
    print(_pad("资产", 34) + _pad("视图", 7) + _pad("信封", 10) + _pad("QA", 7)
          + _pad("sidecar", 9) + _pad("卡版本", 18) + "生成")
    for r in rows:
        print(_pad(r["asset"], 34) + _pad(f"{r['views']}/4+", 7)
              + _pad(r["evidence_status"], 10) + _pad(r["qa_verdict"], 7)
              + _pad("有" if r["sidecar"] else "缺", 9)
              + _pad(r["card"], 18) + r["generated"])
    miss = [r["asset"] for r in rows if not r["sidecar"]]
    print(f"\n合计 {len(rows)} 件｜sidecar 缺 {len(miss)} 件"
          + (f"：{', '.join(miss)}" if miss else ""))
    if getattr(a, "strict", False):
        # 只闸结构完整度：视图不齐 / 缺 sidecar / 卡版本旧。QA 过不过归 qa_verdict，不在这里判。
        bad = []
        for r in rows:
            if r["views"] < 4:      # rev5 起新件渲 5 张（四视图 + q34）；老件 4 张照旧合格
                bad.append(f"{r['asset']}: 视图 {r['views']}/4")
            if not r["sidecar"]:
                bad.append(f"{r['asset']}: 缺 pose_sidecar")
            if r["card"] != "contact_index/v2":
                bad.append(f"{r['asset']}: 卡版本 {r['card']}")
        if bad:
            print("STRICT 未过：\n  " + "\n  ".join(bad))
            return 1
        print("STRICT 通过：结构完整度 12/12 级别（视图 4/4 + sidecar + 卡 v2）")
    return 0


def cmd_audit(a) -> int:
    """薄封装 shot_audit：消掉「同一个审计要记两条命令」的入口税。"""
    from shot import shot_audit
    argv = []
    if a.root:
        argv += ["--root", str(_reports_path(a.root))]
    elif a.target:
        argv.append(str(_reports_path(a.target)))
    else:
        argv += ["--root", str(reports_root() / "shots")]
    if a.json:
        argv += ["--json", a.json]
    return shot_audit.main(argv)


def cmd_hits(a) -> int:
    for tag, e in hits_summary(a.min, a.min_each, a.min_days, a.evidence_ratio,
                               a.min_active_days, a.allow_cross_epoch).items():
        state = "READY" if e["ready"] else "BLOCKED"
        span = "N/A" if e["span_days"] is None else "%.1fd" % e["span_days"]
        print(f"{state:<8}{tag:<12} runs={e['runs']} spec_hit={e['spec_hit_runs']} "
              f"covered={e['covered']} full={e['full']} "
              f"ev={e['evidence_epoch']}:{e['evidence_full']}/{e['evidence_cov']}({e['evidence_ratio']:.0%}) "
              f"epoch={e['epoch_max'] or '-'}:{e['epoch_max_n']} 活跃日={e['active_days']} "
              f"bare={e['bare']} partial={e['partial']} 接管资产={e['covered_assets']} "
              f"命中资产={e['spec_hit_assets']} 跨度={span}")
        for src, n in sorted(e["per_asset"].items()):
            print(f"         · {os.path.basename(src)}: {n}（全功能 {e['per_asset_full'].get(src, 0)}）")
        for why in e["reasons"]:
            print(f"         ! {why}")
        print("         距 READY：" + _gap_line(e, a))
    return 0


def build_parser() -> argparse.ArgumentParser:
    global CONF_ACTIONS, CONF_RENDER_ACTIONS
    ap = argparse.ArgumentParser(description="截图栈唯一入口")
    sub = ap.add_subparsers(dest="verb", required=True)
    ls = sub.add_parser("list")
    ls.add_argument("--asset", default="")
    ls.set_defaults(func=cmd_list)
    rd = sub.add_parser("render")
    rd.add_argument("--asset", required=True)
    rd.add_argument("--spec", default=None, help="只在需要单镜头覆盖时给")
    rd.add_argument("--size", type=int, default=0)
    rd.add_argument("--outdir", default="")
    rd.add_argument("--only", default="")
    rd.set_defaults(func=cmd_render)
    cv = sub.add_parser("cover")
    cv.add_argument("--source", required=True)
    cv.add_argument("--mode", default="")
    cv.add_argument("--outdir", default="")
    cv.add_argument("--tag", default="")
    cv.set_defaults(func=cmd_cover)
    hm = sub.add_parser("hits")
    hm.add_argument("--min", type=int, default=20)
    hm.add_argument("--min-each", type=int, default=5, help="每个资产各自的下限")
    hm.add_argument("--min-days", type=int, default=7, help="首末 covered 的日历跨度下限")
    hm.add_argument("--min-active-days", type=int, default=0,
                    help="有 covered 的不同日期数下限（0=只查首末差，突击风险自担）")
    hm.add_argument("--allow-cross-epoch", action="store_true",
                    help="允许跨 epoch 合并计数（需在文档里写明理由）")
    hm.add_argument("--evidence-ratio", "--grid-ratio", dest="evidence_ratio", type=float, default=0.9,
                    help="全功能(evidence)占比下限（sidecar 证据；--grid-ratio 为旧别名）")
    hm.set_defaults(func=cmd_hits)
    as_ = sub.add_parser("assets", help="盘点已落盘的生产资产：视图/信封/QA/sidecar/卡版本")
    as_.add_argument("--root", default="", help="默认 _rigcheck/reports/shots")
    as_.add_argument("--json", default="", help="机读落盘")
    as_.add_argument("--strict", action="store_true",
                     help="结构闸：视图 4/4 + sidecar + 卡 v2，任一不合格退出 1")
    as_.set_defaults(func=cmd_assets)
    au = sub.add_parser("audit", help="审计：单目录 / --root 全树（转发 shot_audit）")
    au.add_argument("target", nargs="?", default="")
    au.add_argument("--root", default="")
    au.add_argument("--json", default="")
    au.set_defaults(func=cmd_audit)
    st = sub.add_parser("selftest")
    st.set_defaults(func=cmd_selftest)
    CONF_ACTIONS = [x for p in sub.choices.values() for x in p._actions]
    CONF_RENDER_ACTIONS = [x for x in sub.choices['render']._actions]
    return ap


if __name__ == "__main__":
    args = build_parser().parse_args()
    sys.exit(args.func(args))

# 包 shot/ 的 __init__ 用 * 再导出（2026-12-13）：根 shot_root 与包 shot 曾同名互遮
__all__ = ['specs','match','engine_sha','registry','resolve_front_axis','cmd_list','resolve_outdir','spec_argv','render_specs','cmd_render','cmd_selftest','covering','render_token','primary_spec_of','primary_spec','source_key','expected_views','count_views','record_hit','cmd_cover','hits_summary','asset_rows','cmd_assets','cmd_audit','cmd_hits','build_parser']
