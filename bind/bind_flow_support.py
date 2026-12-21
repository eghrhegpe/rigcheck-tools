# -*- coding: utf-8 -*-
"""bind/flow_support.py — bind_flow 阶段生命周期纯逻辑（不 import bpy，可单测）。

2026-12-19（锐评整改 P0）从 bind_flow.main() 抽出：
  - `run_report`  跑会写 JSON 的阶段：先删旧报告，只认这次新写出的文件
                  （复用 work 目录时，失败阶段不再读上一次运行残留的 03_audit/04_gate）；
  - `report_rc`   rc=0 但报告没产出 → 按失败收口（不许静默当成功）；
  - `old_rc_of`   最终退出码聚合：闸门(4) > 审计(3) > 视图(3) > 0；
  - `versioned_path`  自愈阶段产物不覆盖旧文件（manifest 里每个 sha 都对应一份可复现产物）。
"""
import math
import os
import shutil
import sys
from pathlib import Path

from proc_io import atomic_write_bytes, read_json
from paths_hash import sha256_file as _sha256_file


def run_report(fn, args, path):
    """跑阶段 fn(args) 并读 path 的 JSON。返回 (rc, doc|None)。

    先删旧文件：若 fn 没写出新报告，doc 为 None（调用方用 report_rc 收口），
    绝不把上一次运行留下的同名报告当本次读数。
    """
    try:
        if os.path.exists(path):
            os.remove(path)
    except OSError as e:
        print(f"[WARN][PARSER] 清理旧报告失败 {os.path.basename(path)}：{e}", file=sys.stderr)
    rc = fn(args)
    if not os.path.isfile(path):
        print(f"[WARN][PARSER] {os.path.basename(path)} 未产出（rc={rc}）", file=sys.stderr)
        return rc, None
    try:
        return rc, read_json(path)
    except Exception as e:
        print(f"[WARN][PARSER] {os.path.basename(path)} 读取失败：{type(e).__name__}: {e}",
              file=sys.stderr)
        return rc, None


def report_rc(rc, doc):
    """阶段退出码：报告缺失/读坏时即使 rc=0 也按失败（4）收口。"""
    if doc is None:
        return rc if rc else 4
    return rc


def mark_abort(manifest, stage, rc, qa):
    """中途拒跑/阻断时把原因写进 manifest：不留「只有半截产物、没有清单」的黑洞。"""
    manifest["aborted_stage"] = stage
    manifest["aborted_rc"] = rc
    manifest["aborted_qa"] = qa
    manifest.setdefault("verdict", "ABORTED")
    return manifest


def old_rc_of(rc, grc, views_enabled, vrc):
    """最终退出码（未启用严格六档时）：闸门(4) > 审计(3) > 视图(3) > 0；
    任一阶段 rc=2（输入/用法错误）保留为 2，不再被压成资产失败 3/4。"""
    if grc != 0:
        return 2 if grc == 2 else 4
    if rc != 0:
        return 2 if rc == 2 else 3
    if views_enabled and vrc != 0:
        return 2 if vrc == 2 else 3
    return 0


# 文件完整 SHA-256（64 位 hex）的公开入口：实现就是 paths_hash.sha256_file，
# 不再包一层薄封装（口径单源；manifest 的 `sha256` 不得用短指纹冒充）。
file_sha256 = _sha256_file


# 端到端流默认全量转发给 bind_gate 的选项：闸门里真正的覆盖/模式开关不能再被
# bind_flow 的白名单吃掉（历史事故：flow 默认只扫两根上臂骨，腿/腰/前臂全盲）。
# 路径类参数（--json）由 gate_cli_args 自己给，不在此表里。
GATE_PASSTHROUGH = (
    "max-share", "min-cov", "min-move-mm", "min-moved-verts", "max-owner",
    "rigid-accessory-ext", "rigid-warn", "rigid-fail", "rigid-exempt-distal", "rigid-part-min",
    "deform-bones", "deform-check", "deform-x", "deform-z", "deform-model",
    "limit-skin", "limit-hair", "limit-cloth", "g6-abs-mm",
    "g6-shadow-refine", "g6-shadow-mode",
    "torso-check", "torso-bones", "torso-classes", "torso-deg", "torso-skin",
    "torso-abs-floor", "torso-spike-rate",
    "chain-mode", "finger-mode", "finger-expect", "finger-geo-ref", "finger-geo-tol",
    "finger-merge",
    "pen-check", "pen-hair-max", "pen-near",
    "clip-check", "clips", "clip-pick", "clip-step", "clip-dead", "clip-wild",
    "clip-max", "clip-min-bone-mm",
    "probe-bones", "probe-deg", "probe-empty", "part-min-verts", "tags", "arm",
    "union", "union-class", "engine", "hair-arm-exempt",
    "section-matrix", "section-px", "section-scale",
)


def gate_cli_args(o, gate_json):
    """组装 bind_gate 参数：保留旧白名单全部项，并转发探针/模式/阈值选项。

    未设置或空串的项不转发，让 bind_gate 使用自己的默认值（当前默认探针 wide）。
    """
    args = ["--", "--json", gate_json, "--quiet"]
    for k in GATE_PASSTHROUGH:
        v = o.get(k)
        if v is not None and str(v) != "":
            args += ["--" + k, str(v)]
    return args


def copy_source_snapshot(src, work):
    """把整模复制到 `<work>/00_src.blend`（split_contract --src 的自带零面积面基线）。

    不复制的话 bind_flow 传的 00_src.blend 根本不存在，split_contract 的 `isfile` 判断
    会让源/切件归因整段静默失效。原子替换，复用 work 目录时不会留半截文件。
    """
    dst = os.path.join(work, "00_src.blend")
    os.makedirs(work, exist_ok=True)
    if os.path.exists(dst):
        try:
            if os.path.samefile(src, dst):
                return dst
        except OSError:
            pass
    tmp = f"{dst}.{os.getpid()}.tmp"
    try:
        shutil.copyfile(src, tmp)
        atomic_write_bytes(dst, Path(tmp).read_bytes())
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return dst


def contract_stage_record(gate, gate_json):
    """拆件出口契约的阶段记录：与其它 stage 同 schema（out + 完整 sha256）。"""
    return {"stage": "split_contract", "tool": "split_contract.py",
            "report_only": False, "block": "zero_area,transforms,material",
            "rc": gate.get("rc"), "json": gate_json,
            "out": gate_json,
            "sha256": file_sha256(gate_json) if os.path.isfile(gate_json) else None,
            "critical": gate.get("critical"), "new_islands": gate.get("new_islands"),
            "lost_islands": gate.get("lost_islands"), "rc_class": gate.get("rc_class")}


def head_follow_decision(requested, has_bone, has_prop):
    """解析 --head-follow：有 torso[head_follow] 就写；缺属性时 1.0 记录未施加，
    非 1.0 明确报错（不能静默降级成默认值假装生效）。"""
    try:
        hf = float(1.0 if requested is None else requested)
    except (TypeError, ValueError):
        return {"ok": False, "value": None, "applied": False,
                "error": "head-follow 不是数字：%r" % (requested,)}
    if not math.isfinite(hf):
        return {"ok": False, "value": hf, "applied": False,
                "error": "head-follow 必须是有限数：%r" % (requested,)}
    if has_bone and has_prop:
        return {"ok": True, "value": hf, "applied": True, "reason": ""}
    if hf != 1.0:
        return {"ok": False, "value": hf, "applied": False,
                "error": "骨架没有 torso[head_follow] 属性，无法施加 --head-follow=%g" % hf}
    return {"ok": True, "value": hf, "applied": False,
            "reason": "骨架没有 torso[head_follow] 属性（默认 1.0，无需写入）"}


def archive_canonical(path, tag, stages):
    """覆盖标准产物前留档：把旧内容复制到 `<name>_pre_<tag><ext>`，并把 manifest 里
    指向标准路径的最近一条 stage 改成指向留档（sha 同步重算、标 superseded_by）。
    这样「标准路径永远是最新」与「旧 stage 的 sha 永远可复现」同时成立。
    """
    if not os.path.isfile(path):
        return None
    arch = versioned_path(path, "pre_" + tag)
    tmp = f"{arch}.{os.getpid()}.tmp"
    try:
        shutil.copyfile(path, tmp)
        atomic_write_bytes(arch, Path(tmp).read_bytes())
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    for rec in reversed(stages):
        if rec.get("out") == path:
            rec["out"] = arch
            rec["sha256"] = file_sha256(arch)
            rec["superseded_by"] = path
            break
    return arch


def _finite_float(v):
    """把报告里的数值安全转 float（非数/缺失返回 None，不让脏读数误触发自愈）。"""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def g6_over_skin_parts(gate, limit):
    """G6 判 FAIL 时仍超过皮肤拉伸阈值的件名（顺序按报告）。
    只认 verdict 含 FAIL 的 skin 件：WARN（例如绝对位移已降到 floor 以下）不该继续糊权重。"""
    g6 = gate.get("g6") if isinstance(gate, dict) else None
    if not isinstance(g6, dict) or "FAIL" not in str(g6.get("verdict") or ""):
        return []
    out = []
    for x in (g6.get("parts") or []):
        if not isinstance(x, dict) or x.get("class") != "skin":
            continue
        v = _finite_float(x.get("p999"))
        if v is not None and v > float(limit) and x.get("part"):
            out.append(str(x["part"]))
    return out


def g6_skin_worst_p999(gate):
    """G6 报告里 skin 件最坏 p99.9 拉伸值（没有读数返回 0.0）。"""
    g6 = gate.get("g6") if isinstance(gate, dict) else None
    if not isinstance(g6, dict):
        return 0.0
    worst = 0.0
    for x in (g6.get("parts") or []):
        if not isinstance(x, dict) or x.get("class") != "skin":
            continue
        v = _finite_float(x.get("p999"))
        if v is not None and v > worst:
            worst = v
    return worst


def g6_should_continue_heal(round_done, max_rounds, before_worst, after_worst):
    """已做完一轮后是否还值得继续：轮数未满且最坏 skin p99.9 有实质下降。
    平台期不再叠平滑，避免为了追阈值把权重越糊越烂。"""
    try:
        return int(round_done) < int(max_rounds) and float(after_worst) < float(before_worst) - 1e-3
    except (TypeError, ValueError):
        return False


def g6t_worst_p999(gate):
    """G6t 报告里最坏件的 p99.9 拉伸值（没有读数返回 0.0）。"""
    g6t = gate.get("g6t") if isinstance(gate, dict) else None
    if not isinstance(g6t, dict) or not isinstance(g6t.get("worst"), dict):
        return 0.0
    v = _finite_float(g6t["worst"].get("p999"))
    return v if v is not None else 0.0


def gate_rank(gate):
    """闸门总判词等级：FAIL=2 > WARN=1 > OK=0；缺失/读坏返回 -1。"""
    v = str((gate or {}).get("verdict") or "").strip().upper()
    if v.startswith("FAIL"):
        return 2
    if v.startswith("WARN"):
        return 1
    if v.startswith("OK"):
        return 0
    return -1


def heal_decision(before_gate, after_gate, target, eps=1e-3):
    """自愈候选是否接受（纯函数）：返回 (accept, reason)。

    规则：after gate 缺失一律拒；总判词变差拒、变好收；同档时只看本次自愈
    对应的读数（target=g6_skin 看 skin 最坏 p99.9，target=g6t 看 G6t 最坏 p99.9），
    必须有实质下降才收。真实蕾娜强制 --limit-cloth 0.5 时 g6t_smooth 把
    G6t 1.635→2.996、G6 cloth 2.706→5.717，必须回滚而不是把更差权重当自愈结果。
    """
    ar = gate_rank(after_gate)
    if ar < 0:
        return False, "after_gate_missing"
    br = gate_rank(before_gate)
    if br >= 0 and ar > br:
        return False, "gate_worsened"
    if br >= 0 and ar < br:
        return True, "gate_improved"
    if target == "g6_skin":
        before, after, label = (g6_skin_worst_p999(before_gate),
                                g6_skin_worst_p999(after_gate), "skin")
    elif target == "g6t":
        before, after, label = (g6t_worst_p999(before_gate),
                                g6t_worst_p999(after_gate), "g6t")
    else:
        return False, "unknown_target"
    if after <= 0:
        return False, label + "_metric_missing"
    if after < before - float(eps):
        return True, label + "_improved"
    return False, label + "_not_improved"


def sheet_records(paths):
    """汇总表逐张留完整 sha256（真实链路会出 p1..pN 多页，只记首张不够可追溯）。"""
    return [{"path": p, "sha256": file_sha256(p)} for p in paths if p and os.path.isfile(p)]


def publish_file(src, canonical):
    """把已产出的版本化文件原子发布到标准路径，返回标准路径的完整 sha256。"""
    parent = os.path.dirname(os.path.abspath(canonical))
    os.makedirs(parent, exist_ok=True)
    tmp = f"{canonical}.{os.getpid()}.tmp"
    try:
        shutil.copyfile(src, tmp)
        atomic_write_bytes(canonical, Path(tmp).read_bytes())
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return file_sha256(canonical)


def versioned_path(path, tag):
    """阶段产物版本化路径：`02_reheat.blend` + `rigid` → `02_reheat_rigid.blend`。"""
    root, ext = os.path.splitext(path)
    return f"{root}_{tag}{ext}"
