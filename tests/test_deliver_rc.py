"""test_deliver_rc — deliver 子步骤崩溃对照测试（R21-F4，2026-11-30）

**为什么有它**：cmd_deliver 旧逻辑把子步骤返回码当「摘要」而不是契约：
probe_deform / glb_probe 崩溃（rc=2）时不产出新报告，reports/ 里上一轮的 JSON 还在，
manifest 照常读到并固化 → asset.json 绿灯，但本轮的形变/动作读数**从未产生**
（台账 R21-F4；AGENTS 硬规矩「交付数字只认本轮读数」的反面）。

**对照策略**（同一合成崩溃场景，manifest 走真实脚本，直接看 asset.json 落出来的读数）：
  S1 旧逻辑复刻：不删旧报告 + 忽略子步骤 rc → 崩溃时旧读数被当本轮固化（假绿灯）
  S2 新逻辑（run.py 现行）：每步开跑前删旧报告 + rc≥2/报告缺失即中止 → 退出码 2、不固化

**合成方式**：stub 掉 run.run / run.in_blender（不跑 Blender），场景 = 预置「上一轮」报告
（failed_poses=999 / action=stale_action / gate findings 带 STALE_GATE 哨兵）+ 指定某步崩溃。
判据：S1 崩溃场景 asset.json 里应出现哨兵（证明旧路吃旧读数）；S2 崩溃场景 rc=2 且 asset.json
不存在（本轮读数缺失 → 不固化）；ok 场景两策略都应落新鲜读数（防「一刀切拒绝固化」）。

R31-F1 追加 crash_bind_norec：check_bind 成功但 records 为空。旧逻辑给 bind="-" 后**继续跑完**，
asset.json 照样 PASS_WITH_LIMITS；现行逻辑按无读数中止（rc=2、不固化）。

R40 复核追加 crash_deform_glb：.blend 侧形变步空跑（全部 skip）触发 GLB 补跑，补跑崩溃。
旧逻辑把 .blend 侧「全 skip」读数当最终读数固化；现行逻辑先删该报告再补跑，崩溃即 rc=2。

跑法：
    python _rigcheck\\test_deliver_rc.py
    python _rigcheck\\test_deliver_rc.py --verbose --keep
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from rigcheck_util import ensure_utf8_stdio   # noqa: E402
ensure_utf8_stdio()

import run as R   # noqa: E402  （cmd_deliver 本体；stub 其外部边界，不碰 Blender）

ORIG_RUN = R.run

# 新鲜读数（本轮探针成功会写这些值）
FRESH_DEFORM = {
    "armature": "Rig", "gate_mm": 8.9, "height_m": 0.991, "poses_run": 438,
    "failed_poses": 260, "poses_blocked": 0, "blocked_bones": [], "named_poses": [],
}
FRESH_ANIM = {"armature": "Rig", "gate_mm": 8.9,
              "frames": [{"action": "idle", "frame": 0, "max_mm": 1.0}]}
FRESH_BIND = {"records": [{"mesh": "Body", "verts": 100, "weighted": 100,
                           "status": "OK:weights", "extra": []}], "unbound": 0}

# .blend 侧形变步「空跑」：选定姿态被 skip（约束/骨名不匹配）→ 触发 GLB 补跑。
# R40 复核：旧版 Stub 永远写 skipped=0，`crash == "deform_glb"` 分支不可达 = 死代码；
# 本场景把它走成真路径（补跑崩溃时 .blend 侧读数不得冒充最终读数）。
FRESH_DEFORM_SKIPPED = dict(FRESH_DEFORM, named_poses=[{"name": "arms_up", "skipped": True}])

# R38-F6 场景：.blend 侧有**非骨架修改器**（glTF 不导出该形变）→ 读数偏乐观，必须改量 GLB。
# 两份读数故意给不同 failed_poses：固化里出现哪个数，就说明固化的是哪一侧。
FRESH_DEFORM_NONEXPORT = dict(
    FRESH_DEFORM, failed_poses=111, measured_from="blend",
    non_exported_modifiers=[{"mesh": "Body", "type": "CORRECTIVE_SMOOTH", "name": "CS"}])
FRESH_DEFORM_GLB = dict(FRESH_DEFORM, measured_from="glb")

# 上一轮残留读数（哨兵值：任何一项出现在 asset.json = 旧读数被固化）
STALE_DEFORM = dict(FRESH_DEFORM, failed_poses=999)
STALE_ANIM = {"armature": "Rig", "gate_mm": 8.9,
              "frames": [{"action": "stale_action", "frame": 0, "max_mm": 999.0}]}
STALE_BIND = {"records": [{"mesh": "Body", "verts": 100, "weighted": 100,
                           "status": "OK:STALE_BIND", "extra": []}], "unbound": 0}


def _proc(cmd, rc=0, out="", err=""):
    return subprocess.CompletedProcess(cmd, rc, out, err)


def _out_of(args):
    a = list(args or [])
    return Path(a[a.index("--out") + 1]) if "--out" in a else None


class Stub:
    """cmd_deliver 的外部边界替身：按 label 模拟各子步骤（成功写报告 / 崩溃不写）。"""

    def __init__(self, glb: Path, crash: str | None, stale: bool = True):
        self.glb = glb
        self.crash = crash          # None / "gate" / "bind" / "bind_norecords" / "deform" / "anim"
                                    # / "split_fail"（只给拆件闸失败用，不在 SCENARIOS 里串两策略）
        self.stale = stale          # True = 预置上一轮报告（故意不删）
        self.calls = []

    def run(self, cmd, label, keep=None, verbose=False, env=None):
        label = label.rsplit("/", 1)[-1]   # run_blender 会把族路径整个当 label 传回来
        self.calls.append(label)
        if label == "glb_gate":
            if self.crash == "gate":
                return _proc(cmd, 2, "", "Traceback: simulated glb_gate crash")
            out = _out_of(cmd)
            # 12-06：validate_ledger 要求 gate 记录带全 geometry/rig 读数（null 会被判不合格）
            out.write_text(json.dumps({"records": [
                {"file": str(self.glb), "verdict": "PASS", "findings": [],
                 "vertices": 50, "triangles": 100, "materials": 3, "images": 2,
                 "height": 1.6, "up_extent": [0.0, 0.0, 1.6],
                 "skins": 1, "joints": 60, "max_influences": 4,
                 "weight_sum_range": [1.0, 1.0], "unweighted_vertices": 0,
                 "animations": [], "morph_targets": 0}]}), encoding="utf-8")
            return _proc(cmd, 0)
        if label in ("glb_probe", "glb_probe.py"):
            is_anim = "--probe" in cmd and cmd[cmd.index("--probe") + 1] == "anim"
            if is_anim:
                if self.crash == "anim":
                    return _proc(cmd, 2, "", "Traceback: simulated anim probe crash")
                _out_of(cmd).write_text(json.dumps(FRESH_ANIM), encoding="utf-8")
                return _proc(cmd, 0)
            # 形变 GLB 补跑（.blend 侧空跑/有非导出修改器时才走到）
            if self.crash == "deform_glb":
                return _proc(cmd, 2)
            _out_of(cmd).write_text(json.dumps(
                FRESH_DEFORM_GLB if self.crash == "deform_nonexport" else FRESH_DEFORM),
                encoding="utf-8")
            return _proc(cmd, 0)
        if label == "manifest":
            return ORIG_RUN(cmd, label, keep=keep, verbose=verbose)   # 真脚本，真固化
        raise AssertionError(f"未预期的 label：{label}")

    def in_blender(self, blend, script, args=None, verbose=False):
        script = script.rsplit("/", 1)[-1]
        self.calls.append(script)
        if script == "split_gate.py":
            # 2026-12-06 起交付第一步是拆件闸（docs/793）：桩必须给判词，否则后续步骤进不去
            if self.crash == "split_badjson":
                _out_of(args).write_text("{ 这不是 JSON", encoding="utf-8")
                return _proc([], 0)   # rc=0 但报告读不出：靠文件内容判崩溃，不看 rc
            verdict = "SPLIT_FAIL" if self.crash == "split_fail" else "SPLIT_PASS"
            _out_of(args).write_text(json.dumps({
                "verdict": verdict,
                "stats": {"parts": 4, "materials": 3, "max_vert_share": 0.42},
                "gates": [],
            }), encoding="utf-8")
            return _proc([], 0 if verdict == "SPLIT_PASS" else 1)
        if script == "bind_check.py":
            if self.crash == "bind":
                return _proc([], 2, "", "Traceback: simulated check_bind crash")
            if self.crash == "bind_norecords":
                # check_bind 跑成功（rc=0）但一条网格记录都没有：旧逻辑 = 零记录零否决
                _out_of(args).write_text(json.dumps({"records": [], "unbound": 0}), encoding="utf-8")
                return _proc([], 0)
            _out_of(args).write_text(json.dumps(FRESH_BIND), encoding="utf-8")
            return _proc([], 0)
        if script.rsplit("/", 1)[-1] == "bind_probe_deform.py":
            if self.crash == "deform":
                return _proc([], 2, "", "Traceback: simulated probe_deform crash")
            if self.crash == "deform_glb":
                # .blend 侧跑通了但全部 skip → 触发 GLB 补跑（补跑在 Stub.run 里崩）
                _out_of(args).write_text(json.dumps(FRESH_DEFORM_SKIPPED), encoding="utf-8")
                return _proc([], 0)
            if self.crash == "deform_nonexport":
                # R38-F6：复合姿态全跑通，但工程里有 glTF 不带的修改器 → 仍须改量 GLB
                _out_of(args).write_text(json.dumps(FRESH_DEFORM_NONEXPORT), encoding="utf-8")
                return _proc([], 0)
            _out_of(args).write_text(json.dumps(FRESH_DEFORM), encoding="utf-8")
            return _proc([], 0)
        raise AssertionError(f"未预期的脚本：{script}")


def setup(tmp: Path):
    """合成资产工作区：空 blend/glb + reports/legacy/ + 上一轮残留报告 + 目标 asset.json。
    残留报告落 legacy/：现行 cmd_deliver 读数写 legacy/（docs/218 根级冻结），
    S2 路径要能读到残留才测得出「旧读数被新鲜读数替换」。"""
    reps = tmp / "reports"
    (reps / "legacy").mkdir(parents=True)
    blend = tmp / "a.blend"
    blend.write_bytes(b"")
    glb = tmp / "a.glb"
    glb.write_bytes(b"")
    asset = "tst_ass"
    paths = {
        "gate": reps / "legacy" / f"{asset}_gate.json",
        "bind": reps / "legacy" / f"{asset}_bind.json",
        "deform": reps / "legacy" / f"{asset}_deform.json",
        "anim": reps / "legacy" / f"{asset}_anim.json",
        "split": reps / "legacy" / f"{asset}_split.json",
    }
    # 上一轮残留：gate 带哨兵 finding、deform failed_poses=999、anim action=stale_action
    # 12-06：validate_ledger 收紧后，gate 记录必须带全 geometry/rig 读数，
    # 否则 manifest 固化时 rig.joints=null 直接被判不合格（rc=2，ok 场景也红）
    paths["gate"].write_text(json.dumps({"records": [{
        "file": str(glb.resolve()), "verdict": "PASS",
        "vertices": 50, "triangles": 100, "materials": 3, "images": 2,
        "height": 1.6, "up_extent": [0.0, 0.0, 1.6],
        "skins": 1, "joints": 60, "max_influences": 4,
        "weight_sum_range": [1.0, 1.0], "unweighted_vertices": 0,
        "animations": [], "morph_targets": 0,
        "findings": [{"level": "WARN", "code": "STALE_GATE_SENTINEL", "msg": "上轮读数"}]}]}),
        encoding="utf-8")
    paths["bind"].write_text(json.dumps(STALE_BIND), encoding="utf-8")
    paths["deform"].write_text(json.dumps(STALE_DEFORM), encoding="utf-8")
    paths["anim"].write_text(json.dumps(STALE_ANIM), encoding="utf-8")
    return asset, blend, glb, tmp / "asset.json", paths


def _ns(asset, blend, glb, out, verbose=False):
    return argparse.Namespace(
        asset=asset, blend=str(blend), glb=str(glb), out=str(out),
        kind="character", source="", deg=45.0, poses=True, step=4,
        note=[], gen=[], gen_variant=[], verbose=verbose)


def legacy_deliver(a, stub: Stub, paths, verbose=False):
    """复刻 R21-F4 之前的 cmd_deliver 主流程：不删旧报告、忽略子步骤 rc。"""
    gate_rep, bind_rep = paths["gate"], paths["bind"]
    deform_rep, anim_rep = paths["deform"], paths["anim"]

    stub.run([sys.executable, "tools/glb/glb_gate.py", str(a.glb), "--out", str(gate_rep), "--quiet"], "glb_gate")
    verdict, ok, bad = R.summarise_gate(gate_rep)

    stub.in_blender(a.blend, "bind/bind_check.py", ["--out", str(bind_rep)])
    recs = json.loads(bind_rep.read_text(encoding="utf-8")).get("records")
    bind, _ = R.parse_bind_records(recs)   # records=[] → "-"（有值，但旧逻辑不因此中止）

    stub.in_blender(a.blend, "bind/bind_probe_deform.py", ["--out", str(deform_rep), "--deg", "45", "--poses"])
    try:
        pd = json.loads(deform_rep.read_text(encoding="utf-8"))
        skipped = sum(1 for r in pd.get("named_poses", []) if r.get("skipped"))
        blocked = pd.get("poses_blocked", 0)
        if skipped or blocked:
            stub.run([sys.executable, "tools/glb/glb_probe.py", "--glb", str(a.glb),
                      "--out", str(deform_rep)], "glb_probe")
    except (OSError, ValueError):
        pass

    stub.run([sys.executable, "tools/glb/glb_probe.py", "--glb", str(a.glb), "--out", str(anim_rep),
              "--probe", "anim", "--step", "4"], "glb_probe")

    flag = {c["role"]: c["manifest_flag"] for c in R.DELIVER_CHAIN}
    cmd = [sys.executable, str(HERE / "tools/asset/manifest.py"), "--asset", a.asset, "--kind", a.kind,
           "--source", a.source, "--blend", a.blend, "--glb", a.glb,
           flag["gate"], str(gate_rep), flag["deform"], str(deform_rep),
           flag["anim"], str(anim_rep), "--bind", bind, "--out", a.out]
    ORIG_RUN(cmd, "manifest", verbose=verbose)   # 真实 manifest：旧读数好不好吃，看它落出什么
    return 1 if (bind != "ok" or bad) else 0


def new_deliver(a, stub: Stub, reps: Path, verbose=False):
    """现行 cmd_deliver：monkeypatch 外部边界后原样调用。"""
    from infrastructure.registry import run_runtime as RT
    saved = (RT.run, RT.in_blender, RT.find_blender, RT.REPORTS)
    RT.run, RT.in_blender, RT.find_blender, RT.REPORTS = stub.run, stub.in_blender, (lambda: "blender"), reps
    try:
        return R.cmd_deliver(a)
    finally:
        RT.run, RT.in_blender, RT.find_blender, RT.REPORTS = saved


def _load(out: Path):
    return json.loads(out.read_text(encoding="utf-8")) if out.exists() else None


def check(scenario: str, crash: str | None, verbose=False, keep=False):
    """跑同一场景的 S1/S2 两策略，返回 (s1_ok, s2_ok, 行文本)。"""
    rows, results = [], {}
    for tag in ("S1", "S2"):
        tmp = Path(tempfile.mkdtemp(prefix=f"r21f4_{scenario}_{tag}_"))
        asset, blend, glb, out, paths = setup(tmp)
        stub = Stub(glb.resolve(), crash)
        # manifest 的 gate 记录按文件路径匹配（AGENTS 出库坑）：一律喂 resolve 后的长路径，
        # 否则 mkdtemp 的 8.3 短路径会让 manifest 判「没有当前 glb 的记录」退出 1
        a = _ns(asset, blend.resolve(), glb.resolve(), out)
        if tag == "S1":
            rc = legacy_deliver(a, stub, paths, verbose)
        else:
            rc = new_deliver(a, stub, tmp / "reports", verbose)
        doc = _load(out)

        if crash == "deform_nonexport":
            # R38-F6：旧逻辑把「.blend 侧偏乐观读数」直接固化（111 + 标了偏乐观）；
            # 现行逻辑改量 GLB（260、measured_from=glb、无 caveat）。
            dp = ((doc or {}).get("checks") or {}).get("deform_probe") or {}
            if tag == "S1":
                ok = (doc is not None and dp.get("failed_poses") == 111
                      and dp.get("measured_from") == "blend"
                      and dp.get("readout_caveat") == "blend_side_optimistic"
                      and dp.get("non_exported_modifiers"))
            else:
                ok = (rc == 0 and doc is not None and dp.get("failed_poses") == 260
                      and dp.get("measured_from") == "glb"
                      and not dp.get("readout_caveat"))
        elif crash is None:
            # 两策略都该固化新鲜读数
            ok = (rc == 0 and doc is not None
                  and ((doc.get("checks") or {}).get("deform_probe") or {}).get("failed_poses") == 260
                  and "stale_action" not in (((doc.get("checks") or {}).get("anim_probe") or {}).get("by_action") or {}))
        elif tag == "S1":
            # 旧逻辑复刻：崩溃但 asset.json 仍被旧读数固化（bug 复现）
            if crash == "deform":
                ok = doc is not None and ((doc.get("checks") or {}).get("deform_probe") or {}).get("failed_poses") == 999
            elif crash == "anim":
                ok = doc is not None and "stale_action" in (((doc.get("checks") or {}).get("anim_probe") or {}).get("by_action") or {})
            elif crash == "gate":
                ok = doc is not None and any(f.get("code") == "STALE_GATE_SENTINEL"
                                              for f in (((doc.get("checks") or {}).get("glb_gate") or {}).get("findings") or []))
            elif crash == "bind_norecords":
                # 旧逻辑：绑定步零记录 → bind 记成 "-"，但流程不中止，asset.json 仍是 PASS_WITH_LIMITS
                ok = (doc is not None and doc.get("bind") == "-"
                      and doc.get("status") == "PASS_WITH_LIMITS"
                      and "deform_probe" in (doc.get("checks") or {}))
            elif crash == "deform_glb":
                # 旧逻辑：GLB 补跑崩溃被忽略 → .blend 侧「全 skip」读数被当最终读数固化
                ok = doc is not None
            else:   # bind：旧逻辑读残留「OK」读数 → bind="ok"、rc=0，崩溃完全不可见
                ok = rc == 0 and doc is not None
        else:
            # 新逻辑：崩溃 → rc=2 且不固化（asset.json 不产生）；且崩溃步的报告不残留
            rep_key = "deform" if crash == "deform_glb" else crash
            missing_rep = not paths[rep_key].exists() if rep_key in ("gate", "deform", "anim") else True
            ok = rc == 2 and not out.exists() and missing_rep
        results[tag] = ok
        rows.append(f"{scenario:<14} {tag} rc={rc} asset.json={'有' if out.exists() else '无'}"
                    f"  {'✓' if ok else '✗ FAIL'}")
        if verbose:
            print("\n---", scenario, tag, "---")
            if doc is not None:
                print("checks keys:", list((doc.get("checks") or {}).keys()))
                print("deform failed_poses:", ((doc.get("checks") or {}).get("deform_probe") or {}).get("failed_poses"))
                print("anim actions:", list(((doc.get("checks") or {}).get("anim_probe") or {}).get("by_action") or {}))
        if not keep:
            shutil.rmtree(tmp, ignore_errors=True)
    return results["S1"], results["S2"], "\n".join(rows)


def split_read_check(verbose=False, keep=False):
    """拆件闸 rc=0 但报告读不出：交付也必须是 rc=2、不产 asset.json。

    `cmd_deliver` 的判据是「文件能不能读出」，不是 rc——Blender 内部抛异常时
    仍可能以 0 退出，一条读不出的报告比一条红的更危险（后面会拿空读数当通过）。"""
    tmp = Path(tempfile.mkdtemp(prefix="r21f4_splitread_"))
    asset, blend, glb, out, paths = setup(tmp)
    stub = Stub(glb.resolve(), "split_badjson")
    a = _ns(asset, blend.resolve(), glb.resolve(), out)
    rc = new_deliver(a, stub, tmp / "reports", verbose)
    ok = rc == 2 and not out.exists()
    print(f"{'split_badjson':<16} {'S2':<3} rc={rc} asset.json={'有' if out.exists() else '无'}"
          f"  {'✓' if ok else '✗ FAIL'}")
    if not keep:
        shutil.rmtree(tmp, ignore_errors=True)
    return ok


def split_fail_check(verbose=False, keep=False):
    """拆件闸 FAIL（2026-12-06 定的口）：交付当场拒绝——rc=1、不产 asset.json、
    不往下跑结构闸。这条不能靠 SCENARIOS 双策略对照表达（S1 旧链里根本没有这道闸）。"""
    tmp = Path(tempfile.mkdtemp(prefix="r21f4_splitfail_"))
    asset, blend, glb, out, paths = setup(tmp)
    stub = Stub(glb.resolve(), "split_fail")
    a = _ns(asset, blend.resolve(), glb.resolve(), out)
    rc = new_deliver(a, stub, tmp / "reports", verbose)
    rep = paths["split"]
    rep_doc = json.loads(rep.read_text(encoding="utf-8")) if rep.exists() else {}
    ok = (rc == 1 and not out.exists() and rep_doc.get("verdict") == "SPLIT_FAIL"
          and "glb_gate" not in " ".join(stub.calls))   # 拒绝在第一步，结构闸不该被调到
    print(f"{'crash_split':<16} {'S2':<3} rc={rc} asset.json={'有' if out.exists() else '无'}"
          f"  拆件报告={'SPLIT_FAIL' if rep_doc else '无'}  {'✓' if ok else '✗ FAIL'}")
    if not keep:
        shutil.rmtree(tmp, ignore_errors=True)
    return ok


SCENARIOS = (("crash_gate", "gate"), ("crash_bind", "bind"),
             ("crash_bind_norec", "bind_norecords"),
             ("crash_deform", "deform"), ("crash_deform_glb", "deform_glb"),
             ("deform_nonexport", "deform_nonexport"),
             ("crash_anim", "anim"), ("ok", None))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--keep", action="store_true", help="保留临时工作区（排查用）")
    a = ap.parse_args()

    print("deliver 子步骤崩溃对照测试（R21-F4）：判据 = asset.json 里的读数是谁的\n")
    print(f"{'场景':<16} {'策略':<3} 结果")
    print("-" * 72)
    all_ok = True
    for scenario, crash in SCENARIOS:
        s1, s2, text = check(scenario, crash, a.verbose, a.keep)
        print(text)
        # 期望：S1 在崩溃场景复现 bug（ok=True 表示「旧读数被固化」），ok 场景两策略都新鲜
        all_ok &= s1 and s2

    all_ok &= split_fail_check(a.verbose, a.keep)
    all_ok &= split_read_check(a.verbose, a.keep)

    n_crash = sum(1 for _, c in SCENARIOS if c)
    print("\n== 判读 ==")
    print(f"S1（旧逻辑复刻）：{n_crash} 个崩溃场景全部仍落 asset.json"
          " = 假绿灯（子步骤无读数被当成通过，或残留读数顶替本轮）")
    print(f"S2（现行逻辑）：{n_crash} 个崩溃场景全部 rc=2、不固化、崩溃步报告不残留；"
          "ok 场景正常固化新鲜读数")
    print(f"\n总判定: {'PASS' if all_ok else 'FAIL'}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())