# -*- coding: utf-8 -*-
"""workflows/delivery/delivery.py — `deliver` 出库编排链（从 run.py 下沉的领域实现）。

`run.py` 只保留 `cmd_deliver` 参数适配/入口薄壳；步骤表、范围计划、产物报告、
崩溃护栏与各并联探针（g1gate/hand/defects/shots）都在这里。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from proc_io import py_argv, read_json, run_capture  # noqa: E402
from rigcheck_tools import DELIVER_CHAIN, TOOLS  # noqa: E402
from rigcheck_util import write_json  # noqa: E402
from infrastructure.registry import blender_path  # noqa: E402
from infrastructure.registry import run_runtime as rt  # noqa: E402
from infrastructure.registry.pipeline_spec import DELIVER_STEP_SPECS, DELIVER_STEPS  # noqa: E402
import registry  # noqa: E402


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

    失败不拦交付（照 --g1gate auto 的口径）：打印 + 落 error.log，返回 ""，
    manifest 就不写 checks.shots——「没留下图」要在日志里可见，不能装成留下过。
    """
    from deliver import deliver_shots as _dsh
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


def _deliver_g1gate(a, asset, tag, rep_dir, glb):
    """--g1gate auto/显式：只冻结读数，不改交付裁决（闸崩了也照常交付）。"""
    if getattr(a, "g1gate", "") == "auto":
        s3_json = rep_dir / f"{asset}{tag}_g1gate.json"
        err_log = rep_dir / f"{asset}{tag}_g1gate_error.log"
        print(f"  g1gate auto → {s3_json.name}（只记录，不拦交付）")
        try:
            from tools.gate import g1gate as _s3
            _s3.main([str(glb), "--json", str(s3_json)])
            if err_log.exists():
                err_log.unlink()          # 上一轮崩溃日志已过时，别让旧坑冒充新坑
            a.g1gate = str(s3_json)
        except Exception as e:  # 读数异常不该把交付整条链带走
            # 但必须留痕：吞掉 traceback = 同类 bug 再埋几个月（rev=2 的 GLB KeyError 就是这么埋的）。
            import traceback
            err_log.write_text(
                f"# g1gate auto 失败\n# glb: {glb}\n# asset: {asset}{tag}\n"
                f"# {type(e).__name__}: {e}\n\n" + traceback.format_exc(), encoding="utf-8")
            print(f"  g1gate auto 失败（{type(e).__name__}: {e}）→ {err_log.name}；"
                  "本次不冻结 checks.g1gate")
            a.g1gate = ""
    elif getattr(a, "g1gate", ""):
        err_log = rep_dir / f"{asset}{tag}_g1gate_error.log"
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
        p_h = rt.run_blender("hand_accept.py", ["--side", "both", "--json", str(hand_json)],
                          blend=blend, verbose=a.verbose)
        if rt._crash("手部验收", p_h, hand_json):
            if a.hand == "fail":
                rt._die("手部验收崩溃（rc=%s）→ 本轮无手部读数，交付中止" % p_h.returncode)
        else:
            try:
                hrep = read_json(hand_json)
                hstate, hwhy = rt.hand_block_state(hrep, a.hand)
            except Exception as e:      # 报告坏掉也要留痕，不能静默当 PASS
                hstate, hwhy = "SKIP_OR_BROKEN", f"报告读不出：{type(e).__name__}: {e}"
            print(f"  手部验收 {hstate}：{hwhy}")
            if a.hand == "fail" and hstate in ("FAIL", "SKIP_OR_BROKEN"):
                rt._die(f"hand fail：{hwhy} → 见 {hand_json.name}")


def _deliver_defects(a, asset, tag, rep_dir, glb):
    """--defects：判词来自「印得出/看得见」两轴。auto 只记账，strict 用 render 硬线拦。"""
    if getattr(a, "defects", ""):
        d_json = rep_dir / f"{asset}{tag}_defects.json"
        err_log = rep_dir / f"{asset}{tag}_defects_error.log"
        print(f"  defects {a.defects} → {d_json.name}")
        try:
            from defect import defect_inv as _di
            _r = _di.measure(str(glb))
            write_json(d_json, _r, indent=1)
            if err_log.exists():
                err_log.unlink()
            si = _r.get("selfint", {}) or {}
            print(f"  defects: render={_r['verdict']['render']} print={_r['verdict']['print']}"
                  f"｜同件≥2mm 自交 {si.get('same_dep_ge_2mm')} 对、翻转 {_r['topology']['flip_edges']} 条、"
                  f"水密={_r['topology']['watertight']}")
            if a.defects == "strict" and _r["verdict"]["render"] != "PASS":
                rt._die(f"defects strict：render 硬线不过（同件≥2mm 自交 {si.get('same_dep_ge_2mm')}、"
                     f"翻转 {_r['topology']['flip_edges']}）→ 见 {d_json.name}")
        except SystemExit:
            raise
        except Exception as e:               # 读数异常不带走整条链，但必须留痕
            import traceback
            err_log.write_text(f"# defects 失败\n# glb: {glb}\n# asset: {asset}{tag}\n"
                               f"# {type(e).__name__}: {e}\n\n" + traceback.format_exc(), encoding="utf-8")
            print(f"  defects 失败（{type(e).__name__}: {e}）→ {err_log.name}")


def _deliver_scope(a) -> tuple[int, int]:
    """`--from/--to` → 步骤下标闭区间。**只认名字不认序号**：`1/5` 是打印布局，
    `--from 3` 到底指 bind 还是 deform 有 0/1-based 歧义，名字不会错。
    """
    def _idx(v, flag, default: int) -> int:
        if not v:
            return default
        s = str(v).strip().lower()
        if s not in DELIVER_STEPS:
            rt._die(f"{flag} {v!r} 不认识：可选 {', '.join(DELIVER_STEPS)}")
        return DELIVER_STEPS.index(s)

    lo = _idx(getattr(a, "from_step", ""), "--from", 0)
    hi = _idx(getattr(a, "to_step", ""), "--to", len(DELIVER_STEPS) - 1)
    if lo > hi:
        rt._die(f"--from {DELIVER_STEPS[lo]} 在 --to {DELIVER_STEPS[hi]} 之后：范围为空")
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
    for i, spec in enumerate(DELIVER_STEP_SPECS):
        name = spec["name"]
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


def _ledger_use_tier(path) -> str:
    """读台账 files.use_tier：deliver 不给 --use-tier 时沿用台账里已声明的档位（缺省 = 默认 full_swap）。"""
    try:
        d = read_json(Path(path))
        v = ((d.get("files") or {}).get("use_tier") or "")
        return v.strip() if isinstance(v, str) else ""
    except Exception:
        return ""


def cmd_deliver(a) -> int:
    asset = a.asset
    _ut = (getattr(a, "use_tier", "") or "").strip()
    if _ut:
        from split.split_gate import USE_TIERS as _UT
        if _ut not in _UT:
            rt._die(f"--use-tier 只认 {_UT}，收到 {_ut!r}")
    if getattr(a, "primary_outfit", ""):
        rt._die("deliver 不支持 --primary-outfit（metadata-only）：先跑 deliver，"
                         "再用 tools/asset/manifest.py --primary-outfit 单独声明顶层归属")
    blend, glb = Path(a.blend).resolve(), Path(a.glb).resolve()
    _dry = getattr(a, "dry_run", False)
    for f in (blend, glb):
        if not f.exists():
            if _dry:      # dry-run 的本职就是把「跑之前该发现的问题」提前说出来
                print(f"  注意： 输入件不存在：{f}")
            else:
                rt._die(f"找不到 {f}")
    rt.REPORTS.mkdir(exist_ok=True)
    # R15-F2/F9：报告文件名后缀从 DELIVER_CHAIN 取（与 manifest 参数同表定义，改一处即三处同步）
    # 多服饰：报告按服装分文件，否则第二套 deliver 会覆盖第一套的 gate/deform/anim 读数。
    # 落点 legacy/：deliver 链读数属跨资产一次性件（docs/218 根级冻结，toollint SKIP_DIRS 豁免 legacy）；
    # 曾硬编码根级，每轮 deliver 都触发 reports-root-frozen 红，事后手搬（matsuri 先例同在 legacy/）。
    _rep_dir = rt.REPORTS / "legacy"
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

    # 三条并联读数（g1gate / hand / defects）挂在链首：`--from gate` 及之后一律不动它们，
    # 否则「只想重跑 bind」也要先烧掉 g1gate 的 GLB 扫描。
    if _lo == 0:
        # `--g1gate auto`：deliver 自己跑 g1gate，不再要求先手工跑一遍再把 JSON 传进来。
        # 只冻结读数（边界/非流形/同线分位/top-3 位置），**不改交付裁决**：g1gate 崩了也照常交付，
        # 因为闸自己崩掉比漏报更难发现（g1gate rev=2 的 GLB 漏映射就是这么埋了一整天）。
        _deliver_g1gate(a, asset, _tag, _rep_dir, glb)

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
        if getattr(a, "g1gate", ""):
            out += ["--g1gate", a.g1gate]
        if getattr(a, "use_tier", ""):
            out += ["--use-tier", a.use_tier]
        return out

    print(f"\n== {asset} ==")
    # R39-F5 / docs/738 方案 F：新交付件应落在 `绑定成品/<服装>/<生成线>/`。
    # **只提醒、不拦、不搬**：老件重跑 deliver 是常态（重跑会洗 known_limits），
    # 在这里拦等于把老件的正常维护路径堵死。搬件由人决定（deliver_layout 给落点）。
    try:
        from deliver import deliver_layout as _dl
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

    # 跨步状态：gate 的坏项数 bad、bind 的判词字符串；各步闭包读写同一份 state。
    _state = {"bad": 0, "bind": None}

    def _step_split():
        # 用途档位（rev4）：--use-tier > 台账 files.use_tier > 默认 full_swap。
        # 档位只放宽「拆件形态」判据；G5/拓扑缺陷仍硬，判定全在 split_gate 一处。
        _tier = ((getattr(a, "use_tier", "") or "").strip()
                 or _ledger_use_tier(a.out) or "full_swap")
        if "split" in _run:
            print("1/5 拆件闸")
            _fresh(split_rep)
            p = rt.in_blender(blend, rt._script("split_gate"),
                           ["--use-tier", _tier, "--out", str(split_rep)], verbose=a.verbose)
            if rt._crash("拆件闸", p, split_rep):
                return 2
            try:
                sgd = read_json(split_rep)
            except (OSError, ValueError):
                print("  注意： 拆件闸报告读取失败——本轮无读数，不固化，退出码 2")
                return 2
        else:
            print("1/5 拆件闸：" + _reuse_note(split_rep, "拆件闸"))
            try:
                sgd = read_json(split_rep)
            except (OSError, ValueError):
                rt._die(f"--from {DELIVER_STEPS[_lo]} 要复用拆件闸读数，但 {split_rep.name} "
                     f"读不到——先跑一次 `--to split` 或全链")
        s_verdict = sgd.get("verdict")
        s_stats = sgd.get("stats") or {}
        _uv = s_stats.get("uv") or {}
        if _tier != "full_swap":
            print(f"  → 档位 use_tier={_tier}：拆件形态判据只记录不拦（G5 逐件带绑定 / 拓扑缺陷仍硬）")
        print(f"  → {s_verdict}（件数={s_stats.get('parts')} "
              f"{'UV重叠=' + str(_uv.get('overlap_cells')) if _uv.get('cells') and _uv.get('parts_with_uv', 0) >= 2 else 'UV=SKIP'} "
              f"最大件顶点={s_stats.get('max_vert_share', 0):.0%}）")
        if str(s_verdict).upper().startswith("SPLIT_FAIL"):
            print("  拒绝交付：拆件形态未过门（docs/793）。没拆件的件先拆件，"
                  "交付口不设豁免（2026-12-06 定：豁免等于把闸门作废）。"
                  "若本件属固定服装档（不承诺拆件），须显式声明 --use-tier fixed_outfit。")
            return 1
        return _stop_after("split", 0)

    def _step_gate():
        if "gate" in _run:
            print("2/5 结构闸门")
            _fresh(gate_rep)
            p = rt.run_py("glb_gate", [str(glb), "--out", str(gate_rep), "--quiet"], verbose=a.verbose)
            if rt._crash("结构闸门", p, gate_rep):
                return 2
        else:
            print("2/5 结构闸门：" + _reuse_note(gate_rep, "结构闸"))
            if not gate_rep.is_file():
                rt._die(f"--from {DELIVER_STEPS[_lo]} 要复用结构闸读数，但 {gate_rep.name} 不存在——"
                     f"先跑一次 `--to gate` 或全链")
        verdict, ok, bad = rt.summarise_gate(gate_rep)
        _state["bad"] = bad
        print(f"  → {verdict} (PASS {ok} / FAIL {bad})")
        return _stop_after("gate", 1 if bad else 0)

    def _step_bind():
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
                return 1 if _state["bad"] else 0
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
            p = rt.run_py("manifest", margs, verbose=a.verbose)
            print("  " + (p.stdout.strip().splitlines()[-1] if p.stdout.strip() else p.stderr.strip()[-300:]))
            if p.returncode >= 2:
                print("  注意： manifest 崩溃——asset.json 未固化完整，退出码 2")
                return 2
            return 1 if _state["bad"] else 0

        if "bind" in _run:
            print("3/5 绑定")
            _fresh(bind_rep)
            p = rt.in_blender(blend, rt._script("check_bind"), ["--out", str(bind_rep)], verbose=a.verbose)
            if rt._crash("绑定步", p, bind_rep):
                return 2
            try:
                recs = read_json(bind_rep).get("records")
            except (OSError, ValueError):
                recs = None
        else:
            print("3/5 绑定：" + _reuse_note(bind_rep, "绑定步"))
            try:
                recs = read_json(bind_rep).get("records")
            except (OSError, ValueError):
                recs = None
        if not recs:
            # R31-F1：绑定判据只留 JSON 一条通道。旧的文本正则回退与 parse_bind_records
            # 是同构的两份判据，探针改文案就静默漂移——宁可不出数，不出第二份数。
            # 空 records 同样按无读数：零网格时「没有一条不合格」不等于「全部合格」。
            print("  注意： 绑定步 JSON 无 records——本轮无读数，不固化，退出码 2")
            return 2
        bind, bind_notes = rt.parse_bind_records(recs)
        extra = sorted({x for r in recs for x in (r.get("extra") or [])})
        print(f"  → bind={bind}" + ("" if bind == "ok" else "  注意："))
        for n in bind_notes:
            print(f"    {n}")
        if extra:
            print(f"    注意： 非骨架修改器 {extra}：glTF 不导出修改器栈，导出后形变可能和 .blend 不一致")
        _state["bind"] = bind
        return _stop_after("bind", 1 if (bind != "ok" or _state["bad"]) else 0)

    def _step_deform():
        if "deform" in _run:
            print(f"4/5 合成形变（每骨单轴 ±{a.deg:g}°）")
            deform_args = ["--out", str(deform_rep), "--deg", a.deg]
            if a.poses:
                deform_args.append("--poses")
            _fresh(deform_rep)
            p = rt.in_blender(blend, rt._script("probe_deform"), deform_args, verbose=a.verbose)
            if rt._crash("形变步", p, deform_rep):
                return 2

            # 交付数字只认 GLB（AGENTS 硬规矩）。两条触发走同一段补跑（判据在 deform_needs_glb）：
            # 空跑 = 约束把旋转接管；非骨架修改器 = glTF 不带修改器栈，引擎几何与 .blend 不同。
            # 不改变无约束且无修改器资产的历史口径（它们 .blend 读数逐位不变）。
            try:
                pd = read_json(deform_rep)
                need_glb, why = deform_needs_glb(pd)
                if need_glb:
                    print(f"  注意： .blend 形变读数不作交付数（{why}），改用 GLB 重跑")
                    # glb_probe 自己 import GLB，不能走 rt.in_blender(glb,...) —— Blender 打不开 GLB。
                    # 它要求 --glb/--out，其余参数原样透传给 probe_deform。
                    glb_args = ["--glb", str(glb), "--out", str(deform_rep), "--deg", str(a.deg)]
                    if a.poses:
                        glb_args.append("--poses")
                    _fresh(deform_rep)   # 补跑前删 blend 侧读数：补跑崩溃时它不得冒充最终读数
                    p2 = rt.run_blender(rt._script("glb_probe"), glb_args,
                                     keep=rt.DIGEST.get(rt._script("glb_probe"), rt.DIGEST[rt._script("probe_deform")]))
                    if rt._crash("GLB 形变补跑", p2, deform_rep):
                        return 2
            except (OSError, ValueError) as e:
                print(f"  注意： 形变报告读取失败，跳过 GLB 补跑：{e}")
        else:
            print("4/5 合成形变：" + _reuse_note(deform_rep, "形变步"))
            if not deform_rep.is_file():
                rt._die(f"--from {DELIVER_STEPS[_lo]} 要复用形变读数，但 {deform_rep.name} 不存在——"
                     f"先跑一次 `--to deform` 或全链")
        return _stop_after("deform", 1 if (_state["bind"] != "ok" or _state["bad"]) else 0)

    def _step_anim():
        if "anim" in _run:
            print("5/5 自带动作逐帧（GLB 侧权威；AGENTS 硬规矩「交付数字只认 GLB」）")
            # R21-F2：deliver 链 anim 环改走 glb_probe --probe anim。
            # 旧路径（rt.in_blender(blend, anim_probe, ...)）在 8 件交付件上实测 14/40 覆盖 + 4 幻影名
            # （test_anim_side.py）：blend 侧动作集与 GLB 导出后不重合，读数无法对应交付件。
            # glb_probe 要求 --glb/--out，其余参数原样透传给 anim_probe（--step）。
            glb_anim_args = ["--glb", str(glb), "--out", str(anim_rep), "--probe", "anim", "--step", str(a.step)]
            _fresh(anim_rep)
            p = rt.run_blender(rt._script("glb_probe"), glb_anim_args,
                            keep=rt.DIGEST.get(rt._script("glb_probe"), rt.DIGEST[rt._script("anim_probe")]))
            if rt._crash("动作步", p, anim_rep):
                return 2
        else:
            print("5/5 自带动作：" + _reuse_note(anim_rep, "动作步"))
            if not anim_rep.is_file():
                rt._die(f"--from {DELIVER_STEPS[_lo]} 要复用动作读数，但 {anim_rep.name} 不存在——"
                     f"先跑一次 `--to anim` 或全链")
        return None

    # 步骤表 DELIVER_STEP_SPECS 只管顺序/报告键；执行体按下表步名取 handler，逐步入栈、非零即停。
    _handlers = {"split": _step_split, "gate": _step_gate, "bind": _step_bind,
                 "deform": _step_deform, "anim": _step_anim}
    for _spec in DELIVER_STEP_SPECS:
        _rc = _handlers[_spec["name"]]()
        if _rc is not None:
            return _rc

    _shots_json = ""
    if _shots_mode == "auto":
        _shots_json = _deliver_shots(a, glb, a.out)
    print("固化 asset.json")
    margs = ["--asset", asset, "--kind", a.kind, "--source", a.source,
             "--blend", str(blend), "--glb", str(glb),
             _flag["gate"], str(gate_rep), _flag["deform"], str(deform_rep), _flag["anim"], str(anim_rep),
             _flag["split"], str(split_rep),
             "--bind", _state["bind"], "--out", a.out]
    margs += _manifest_opts()
    if _shots_json:
        margs += ["--shots", _shots_json]
    p = rt.run_py("manifest", margs, verbose=a.verbose)
    print("  " + (p.stdout.strip().splitlines()[-1] if p.stdout.strip() else p.stderr.strip()[-300:]))
    # 「没跑」必须在交付日志里可见：否则下一轮盘点会看到「checks.g1gate 全缺」，
    # 又分不清是没开、崩了、还是压根没跑（rev=1 的归因错误就是这么来的）。
    if not getattr(a, "g1gate", ""):
        print("  g1gate: not run（checks.g1gate 本次为空；要留读数用 --g1gate auto）")
    if p.returncode >= 2:
        print("  注意： manifest 崩溃——asset.json 未固化完整，退出码 2")
        return 2
    return 1 if (_state["bind"] != "ok" or _state["bad"]) else 0
