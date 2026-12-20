# -*- coding: utf-8 -*-
"""postbind_suite.py — 绑好一个角色后「无脑跑一轮」的总编排

    python3 postbind_suite.py --blend x.blend [--out reports/suite] \
        [--obj-a 动作生成源.obj] [--obj-t 贴图生成源.obj] [--deep] [--quick]

为什么要有：闸门、探针、出图、回归现在有十几个入口，每换一个角色都要人记顺序、
记参数、记哪个 FAIL 该回哪里。这里把顺序和**判词归属**写死一次：

  致命（FAIL 直接让整轮红）：splitgate / bindgate / silhouette（给了源才跑）
  提示（只记 WARN，不进判词）：weights 精确率 / audit 越区 / response 召回
  参考（只出数，判词看 limits--strict）：limits / playback

  默认档：splitgate → bindgate → weights → audit → response → limits → playback → tpose（bind_views --preset tpose）
  --quick：只跑前 3 项（改权重/骨架时用，30 秒级）
  --deep ：加 part_sweep（逐件隔离出图）与 pose_proof（标准姿态矩阵）

产出：`<out>/suite.json`（机读）+ `<out>/suite.md`（给人看的表）。
退出码：任一致命 FAIL → 1；只有提示级异常 → 0（照常交付，但表里标黄）。
"""
from __future__ import annotations
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = str(TOOL_REPO_ROOT)
RUN = os.path.join(HERE, "run.py")
import registry  # noqa: E402
from proc_io import write_json, run_capture, py_argv  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
ensure_utf8_stdio()
from infrastructure.registry import blender_path
BLENDER = blender_path.find()

# (id, 级别, 说明)——顺序即执行顺序，便宜在前
CORE = [
    ("splitgate", "critical", "拆件形态：件数/最大件占比/材质/UV"),
    ("bindgate", "critical", "G1–G8：覆盖/死骨/单骨吞权重/边长拉伸/穿透/真实动作参与"),
    ("partgap", "critical", "件间最小距离：抓剪影层看不见的悬浮/脱离（L0 契约）"),
    ("contract", "critical", "资产卫生五项：零面积面/缺材质/孤岛 strict（变换留给静态件分支）"),
    ("weights", "advisory", "按链摆骨 45° 的权重精确率（只看不该动的没动）"),
    ("audit", "advisory", "越区距离：顶点离自己主导骨多远（>tol 占比）"),
    ("response", "advisory", "召回：该跟的骨跟没跟上（OWNER_OFF / RIGID / CLASS_HINT）"),
]
EXTRA_ARGS = {
    "splitgate": [],
    "bindgate": ["--clip-check", "1"],
    "weights": ["--chain", "arm,leg", "--deg", "45"],
    "audit": [],
    "response": [],
}


def run(cmd, timeout):
    t0 = time.time()
    try:
        p = run_capture(cmd, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr), round(time.time() - t0, 1)
    except subprocess.TimeoutExpired:
        return 124, "TIMEOUT %ds" % timeout, round(time.time() - t0, 1)


from tools.gate import gate_rc
from tools.gate import verdict_map as vm  # 六档 QA 结论（docs/1157，additive）
def verdict_of(rc, txt=""):
    """rc=2 既可能是脚本崩溃、也可能是参数拼错：有 Traceback 判 CRASH，否则 USAGE。"""
    if rc == 3:
        return "FAIL"
    return gate_rc.label(rc, txt)


def tail(txt, n=6):
    lines = [x for x in txt.strip().splitlines() if x.strip()]
    return lines[-n:]


def _asset_manifest(blend):
    d = Path(blend).parent
    for _ in range(6):
        if (d / "asset.json").is_file():
            return d / "asset.json"
        d = d.parent
    return None


def _stage_command(a, sid, out, script):
    if sid == "splitgate":
        return py_argv(RUN, "splitgate", a.blend)
    if sid == "bindgate":
        cmd = py_argv(RUN, "bindgate", "--blend", a.blend, "--json", os.path.join(out, "bindgate.json"), *EXTRA_ARGS[sid])
        manifest = _asset_manifest(a.blend)
        if manifest is not None:
            cmd += ["--register", str(manifest)]
        return cmd
    if sid == "contract":
        # 签名口径（docs/1137 §四）：1.0mm² / 1.0mm，scope=delivery，按位退出码
        return blender_path.blender_argv(BLENDER, registry.find_script(script, "asset_contract.py"), "--tiny-mode", "strict", "--tiny-scope", "delivery", "--tiny-area", str(a.contract_tiny_area), "--tiny-diag", str(a.contract_tiny_diag), "--skip-transforms", "--rc-mode", "mask", "--json", os.path.join(out, "contract.json"), blend=a.blend, exit_code="2")
    if sid == "partgap":
        cmd = blender_path.blender_argv(BLENDER, registry.find_script(script, "part_gap.py"), "--tol", str(a.part_gap_tol), "--json", os.path.join(out, "part_gap.json"), blend=a.blend, exit_code="2")
        if a.part_gap_class_tol:
            cmd += ["--class-tol", a.part_gap_class_tol]
        return cmd
    if sid == "seamrelax":
        stem = os.path.splitext(os.path.basename(a.blend))[0]
        return py_argv(registry.find_script(script, "seam_relax.py"), "--blend", a.blend, "--out", os.path.join(os.path.dirname(a.blend), stem + ".relaxed.blend"), "--json", os.path.join(out, "seamrelax.json"), "--baseline", a.relax_baseline)
    cmd = py_argv(RUN, sid, "--blend", a.blend, *EXTRA_ARGS.get(sid, []))
    if sid in ("weights", "audit", "response"):
        cmd += ["--out", os.path.join(out, sid + ".json")]
    return cmd


def _result(spec, rc, txt, sec, verdict=None):
    sid, level, desc = spec
    if verdict is None:
        verdict = verdict_of(rc, txt)
    bit = ("transforms:1,pivot:2,zero_area:4,material:8,islands:16"
           if sid == "contract" and rc else "")
    row = {"id": sid, "level": level, "desc": desc, "rc": rc,
           "verdict": verdict, "sec": sec, "tail": tail(txt),
           **({"rc_mask_hint": bit} if bit else {})}
    print("[%-9s] %-5s %5.1fs" % (sid, verdict, sec))
    return row


def _run_result(cmd, timeout, spec, results, verdict_fn=None):
    rc, txt, sec = run(cmd, timeout)
    verdict = verdict_fn(rc, txt) if verdict_fn is not None else None
    row = _result(spec, rc, txt, sec, verdict)
    results.append(row)
    return row


def _run_stage(a, spec, out, script=HERE):
    sid, level, desc = spec
    cmd = _stage_command(a, sid, out, script)
    rc, txt, sec = run(cmd, a.timeout)
    if sid == "contract":
        # 哨兵：只有跑完五项 + JSON 写出才会打印 __CONTRACT_RC__=<mask>；
        # 缺这一行 = 中途崩了（异常被吞时 Blender 也会退 0），强制按执行错误 rc=2 记。
        import re as _re
        m = _re.search(r"__CONTRACT_RC__=(\d+)", txt)
        if m:
            rc = int(m.group(1))
        else:
            rc = 2
            txt = txt + "\n[SUITE] 无 __CONTRACT_RC__ 哨兵 → 判执行错误（脚本可能中途崩且退出码被吞）"
    return _result((sid, level, desc), rc, txt, sec)


def _run_core_stages(a, out, script):
    stages = list(CORE)
    if a.quick:
        stages = [s for s in stages if s[0] in ("splitgate", "bindgate", "partgap", "contract")]
    if a.relax:
        # 接缝自动松弛（2026-12-10）：探针超基线才动手，写完落 <stem>.relaxed.blend，
        # 不改 a.blend；判词只做提示级，避免把「修好了」当 FAIL。
        stages.append(("seamrelax", "advisory", "接缝自动定位+带平滑（超 --baseline 才动手）"))
    return [_run_stage(a, spec, out, script) for spec in stages]


def _run_clip_stages(a, out, results):
    # 动作层：能播 + 关节角合规（只出数，严格模式给退出码）
    _run_result(py_argv(RUN, "limits", "--blend", a.blend, "--out", os.path.join(out, "limits.json")),
                a.clip_timeout, ("limits", "advisory", "动画 clip 关节角合规"), results)
    _run_result(py_argv(RUN, "playback", "--blend", a.blend, "--out", os.path.join(out, "playback.json")),
                a.clip_timeout, ("playback", "advisory", "clip 是否能正常播放"), results)
    # 视觉出口：真 T 姿（清 basis + 全静音 + 整链对齐）
    shots = os.path.join(out, "shots")
    _run_result(blender_path.blender_argv(BLENDER, registry.find_script(HERE, "bind_views.py"), "--outdir", shots, "--preset", "tpose", "--views", "front,side", "--res", "720x900", blend=a.blend, exit_code="2"),
                a.clip_timeout, ("tpose_shot", "advisory", "真 T 姿出图"), results)
    return shots


def _run_shot_stage(a, out, script, results, shots):
    # 出图清单体检：每张图都要能自证 blend/机位/工具版本（advisory，先报不拦）
    dirs = [shots] + ([os.path.join(out, "silhouette")] if (a.obj_a or a.obj_t) else [])
    rc_l, txt_l = 0, []
    for d in dirs:
        if not os.path.isdir(d):
            continue
        r1, t1, s1 = run(py_argv(registry.find_script(script, "shot_audit.py"), d), 120)
        rc_l = max(rc_l, r1)
        txt_l.append(t1)
    v = verdict_of(rc_l, txt_l)
    results.append({"id": "shot_audit", "level": "advisory",
                    "desc": "出图清单：覆盖/指纹/血缘/机位",
                    "rc": rc_l, "verdict": v, "sec": 0.0,
                    "tail": tail("\n".join(txt_l))})
    print("[%-9s] %-5s %5.1fs" % ("shot_audit", v, 0.0))


def _run_silhouette_stage(a, out, script, results):
    # 源回归：只有给了源才跑，且是**致命**级（不像原版不能交付）
    if not (a.obj_a or a.obj_t):
        return
    def verdict_fn(rc, txt):
        # rc 是主判据（silhouette_regress 现在 FAIL 退 1）；"VERDICT FAIL" 文本兜底
        # 只覆盖旧版脚本/被别的包装吞掉 rc 的情况，避免输出措辞一变就静默变绿。
        v = verdict_of(rc, txt)
        return "FAIL" if v == "OK" and "VERDICT FAIL" in txt else v
    cmd = blender_path.blender_argv(BLENDER, os.path.join(script, "papers", "silhouette_regress.py"), "--obj-a", a.obj_a or "", "--obj-t", a.obj_t or "", "--out", os.path.join(out, "silhouette"), blend=a.blend, exit_code="2")
    _run_result(cmd, a.timeout,
                ("silhouette", "critical", "源 OBJ 截图回归（rest↔源、T↔源、对称）"),
                results, verdict_fn)


def _run_deep_stage(a, out, script, results):
    if not a.deep:
        return
    cmd = blender_path.blender_argv(BLENDER, os.path.join(script, "papers", "part_sweep.py"), "--out", os.path.join(out, "partsweep"), "--from-json", os.path.join(out, "response.json"), blend=a.blend, exit_code="2")
    _run_result(cmd, a.timeout, ("part_sweep", "advisory", "逐件隔离出图"), results)


def _run_priority_stage(a, out, script, results):
    # 绑定对象优先级：放在出图之后跑，才能把 silhouette 的 S0 结论带进来
    prio = blender_path.blender_argv(BLENDER, registry.find_script(script, "bind_priority.py"), "--out", os.path.join(out, "priority"), blend=a.blend, exit_code="2")
    rj = os.path.join(out, "response.json")
    if os.path.exists(rj):
        prio += ["--response", rj]
    sj = os.path.join(out, "silhouette", "silhouette.json")
    if os.path.exists(sj):
        prio += ["--silhouette", sj]
    def verdict_fn(rc, txt):
        return ("BLOCKED" if "PRIORITY_BLOCKED" in txt else
                "UNTESTED" if "PRIORITY_UNTESTED" in txt else ("FAIL" if rc else "OK"))
    _run_result(prio, a.clip_timeout,
                ("priority", "advisory", "绑定对象优先级：S0 骨架 / P0–P4 件级层级与违规"),
                results, verdict_fn)


def _run_advisory_stages(a, out, script, results):
    shots = _run_clip_stages(a, out, results)
    _run_shot_stage(a, out, script, results, shots)
    _run_silhouette_stage(a, out, script, results)
    _run_deep_stage(a, out, script, results)
    _run_priority_stage(a, out, script, results)


def _write_markdown(path, blend, scope, doc, results):
    fatal = [r for r in results if r["level"] == "critical" and r["verdict"] != "OK"]
    warn = [r for r in results if r["level"] != "critical" and r["verdict"] != "OK"]
    lines = ["# 绑定后回归：%s" % os.path.basename(blend), "",
             "| 阶段 | 级别 | 判 | 秒 | 说明 |", "| --- | --- | --- | --- | --- |"]
    for r in results:
        lines.append("| %s | %s | **%s** | %.1f | %s |"
                     % (r["id"], r["level"], r["verdict"], r["sec"], r["desc"]))
    lines += ["", "总判：**%s**" % doc["verdict"],
              "", "QA 结论：**%s**（docs/1157 六档口径）" % doc["qa_verdict"],
              "", "Scope：`%s` sha256=`%s` date=`%s`" % (
                  scope["asset"], scope["asset_sha256"][:16] + "…", scope["date"])]
    for r in fatal + warn:
        lines += ["", "### %s %s" % (r["id"], r["verdict"]),
                  "```", *r["tail"], "```"]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="绑定后一键回归")
    ap.add_argument("--blend", required=True)
    ap.add_argument("--out", default=None, help="默认 <blend 同目录>/suite")
    ap.add_argument("--obj-a", default=None, help="A 姿生成源 OBJ（可选）")
    ap.add_argument("--obj-t", default=None, help="T 姿生成源 OBJ（可选）")
    ap.add_argument("--deep", action="store_true")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--relax", action="store_true",
                    help="加跑接缝自动松弛（超 --relax-baseline 才动手，产出 <stem>.relaxed.blend）")
    ap.add_argument("--relax-baseline", type=float, default=3.69,
                    help="接缝峰值基线 mm（人工作者 3.69）")
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--clip-timeout", type=int, default=600)
    ap.add_argument("--part-gap-tol", type=float, default=25.0,
                    help="件间距离阈值 mm（默认 25：小于此值算正常贴合/悬饰）")
    ap.add_argument("--part-gap-class-tol", default="",
                    help='按件名前缀放宽："SkirtBow=15,Teacher=15"')
    ap.add_argument("--contract-tiny-area", type=float, default=1.0, help="孤岛硬线 mm²（签名 1.0）")
    ap.add_argument("--contract-tiny-diag", type=float, default=1.0, help="孤岛对角线硬线 mm（签名 1.0）")
    ap.add_argument("--scope-strict", action="store_true",
                    help="scope 出现 ERROR_INVALID_SCOPE（格式坏）时硬拦；缺字段仍只 WARN")
    a = ap.parse_args(argv)

    a.blend = os.path.abspath(a.blend)
    a.obj_a = os.path.abspath(a.obj_a) if a.obj_a else None
    a.obj_t = os.path.abspath(a.obj_t) if a.obj_t else None
    scope = vm.file_scope(a.blend)
    scope_issues = vm.scope_issues(scope, "suite")
    scope_errors = [i for i in scope_issues if i["level"] == "ERROR_INVALID_SCOPE"]
    if scope_errors:
        print("SCOPE " + "; ".join(i["key"] + "=" + str(i["value"]) for i in scope_errors),
              file=sys.stderr)
    if a.scope_strict and scope_errors:
        print("SCOPE_STRICT 拒绝：scope 格式坏，先修输入再跑", file=sys.stderr)
        return 2
    out = os.path.abspath(a.out) if a.out else os.path.join(
        os.path.dirname(a.blend), "suite")
    os.makedirs(out, exist_ok=True)

    script = HERE
    results = _run_core_stages(a, out, script)
    if not a.quick:
        _run_advisory_stages(a, out, script, results)

    fatal = [r for r in results if r["level"] == "critical" and r["verdict"] != "OK"]
    warn = [r for r in results if r["level"] != "critical" and r["verdict"] != "OK"]
    doc = {"schema_rev": 1, "blend": os.path.abspath(a.blend), "out": out,
           "verdict": "FAIL " + " ".join(r["id"] for r in fatal) if fatal else "OK",
           "qa_verdict": vm.from_suite({"stages": results}),
           "scope": scope, "scope_issues": scope_issues,
           "stages": results, "fatal": [r["id"] for r in fatal], "warn": [r["id"] for r in warn]}
    write_json(os.path.join(out, "suite.json"), doc, indent=1)
    path = os.path.join(out, "suite.md")
    _write_markdown(path, a.blend, scope, doc, results)
    print("SUITE %s → %s" % (doc["verdict"], path))
    return 1 if fatal else 0

if __name__ == "__main__":
    raise SystemExit(main())
