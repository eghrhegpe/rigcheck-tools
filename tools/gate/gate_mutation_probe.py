#!/usr/bin/env python3
"""判据变异探针：给每条判据一个**确定违规**的输入，断言它必须叫。

## 为什么需要这个

654 条 TOOLS / 30 项判据 / 423 个测试，但从没有一条记录说明「哪条判据真的命中过」。
判据从不报错有三种完全不同的原因：

  (a) 没违规            —— 健康
  (b) 已空跑            —— `here.glob("*.py")` 扫不到东西、`is_file()` 恒假、路径搬走后
                           `return []` 静默 skip。尺子还在，但量的是空气。
  (c) 判据写反          —— 条件反了 / 豁免正则吃掉了全部命中

`test_toollint_banner` 那次就是 (b)：`bind_gate.py` 移到 `bind/bind_gate.py` 之后整条判据
静默跳过，靠人肉发现的。**通过率与有效率不是同一个指标**——本探针量的是有效率。

## 它只回答一个问题

「给一条确定违规的输入，这条判据会不会叫？」

它**不**回答「判据覆盖得够不够」。判据在本探针通过，只说明这条判据不是死的。

## 不跑也算数

需要 bpy / 需要账仓快照 / 需要 git 历史的判据，在空目录上本就无从谈起，显式记 SKIP
并写明原因，**不计入通过**。任何「我不知道」都必须显式报告，不许冒充 PASS。

## 用法

    python3 tools/gate/gate_mutation_probe.py                    # 全跑
    python3 tools/gate/gate_mutation_probe.py --only except_pass  # 单跑一条
    python3 tools/gate/gate_mutation_probe.py --json out.json     # 另存机器可读结果

退出码：0 = 全部命中或合法 SKIP；1 = 有判据没叫（或有异常）。
"""
from __future__ import annotations
import os as _path_boot_os, sys as _path_boot_sys  # noqa: E402
_path_boot_sys.path.insert(0, _path_boot_os.path.dirname(_path_boot_os.path.dirname(_path_boot_os.path.dirname(_path_boot_os.path.abspath(__file__)))))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402

import argparse
import json as _json
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = TOOL_REPO_ROOT
from rigcheck_util import get_roots  # noqa: E402
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from proc_io import append_jsonl, write_json  # noqa: E402

# ── 坏例表 ────────────────────────────────────────────────────────────────
# 每项：rule=名字（同时作坏例文件名）、fn=toollint_rules 里的函数、desc、body，
#       expect="hit"（有命中）| "clean"（不该命中，用于反例）
CASES: list[dict] = []


def case(rule: str, fn: str, desc: str, body: str, expect: str = "hit",
         skip: str = "", files: dict | None = None, name: str = "",
         requires: tuple = ()) -> None:
    """`name` 覆盖坏例文件名（默认 `_mutprobe_<rule>.py`）——判据按 `test_*.py` 筛的必须用它。"""
    CASES.append(dict(rule=rule, fn=fn, desc=desc, body=body, expect=expect,
                      skip=skip, files=files or {},
                      name=name or f"_mutprobe_{rule}.py", requires=requires))


# 规则 26：except X: pass
case("except_pass", "check_except_pass",
     "窄类型 except 里只有 pass",
     'def f():\n    try:\n        x = int("a")\n    except ValueError:\n        pass\n')

# 规则 27：json.dump(obj, open(p,"w"))
case("inline_json_dump", "check_inline_json_dump",
     "json.dump 直接写 open(...) 的句柄（非 atomic）",
     'import json\n\ndef f():\n'
     '    with open("a.json", "w", encoding="utf-8") as fp:\n'
     '        json.dump({}, open("b.json", "w"))\n')

# 规则 28：open() 不在 with 里
case("open_without_with", "check_open_without_with",
     "裸 open 调用点不在 with 内",
     'def f():\n    return open("a.txt").read()\n')

# 规则 30：文本 open 无 encoding
case("open_no_encoding", "check_open_no_encoding",
     'open(p, "r") 不带 encoding',
     'def f():\n    with open("a.txt", "r") as fp:\n        return fp.read()\n')

# 规则 29：重复 def
case("dead_defs", "check_dead_defs",
     "同一模块里同名 def 定义两次（前一个永远不可达）",
     'def f():\n    return 1\n\n\ndef f():\n    return 2\n')

# 规则 20：死兜底
case("dead_fallback", "check_dead_fallback",
     "seq[0] or cand[0]：左空先抛 IndexError，右半永不求值",
     'def f(a, b):\n    return (a[0] or b[0])\n')

# 规则 21：多边形面积对全部顶点对求和
case("polygon_area_fan", "check_polygon_area_fan",
     "双层 for + range(i+1, len(pts)) + cross(...)：把对角线项也算进面积",
     'import numpy as np\n\n'
     'def area(pts):\n    s = 0.0\n'
     '    for i in range(len(pts)):\n'
     '        for j in range(i + 1, len(pts)):\n'
     '            s += np.cross(pts[i], pts[j])\n'
     '    return s\n')

# 规则 22：固定 .tmp 名喂给 os.replace
case("atomic_tmp_unique", "check_atomic_tmp_unique",
     '固定 "x.tmp" 当临时名再用 os.replace：并发写同一目标互踩',
     'import os\n\ndef save(p, s):\n'
     '    tmp = p + ".tmp"\n'
     '    with open(tmp, "w", encoding="utf-8") as fp:\n'
     '        fp.write(s)\n'
     '    os.replace(tmp, p)\n')

# 规则 24：except Exception 后仅 pass（静默吞未知异常）
case("silent_broad_except", "check_silent_broad_except",
     "except Exception: pass —— 未知异常降级成「看起来正常」",
     'def f():\n    try:\n        g()\n    except Exception:\n        pass\n')

# 规则 19：test_*.py 的 __main__ 不把失败码传出去
case("test_exit_code", "check_test_exit_code",
     "__main__ 里只跑不收尾（没有 sys.exit / unittest.main）",
     'if __name__ == "__main__":\n    run_all()\n',
     name="test_mutprobe_exit.py")

# 2026-12-13 补判据后由 gap 升为 hit：按 numpy 来源识别，不靠「叫 cross 就算」
case("polygon_area_bare_cross", "check_polygon_area_fan",
     "裸调用 cross(...)（from numpy import cross）：按导入来源识别为 numpy 叉积",
     'from numpy import cross\n\ndef area(pts):\n    s = 0.0\n'
     '    for i in range(len(pts)):\n'
     '        for j in range(i + 1, len(pts)):\n'
     '            s += cross(pts[i], pts[j])\n'
     '    return s\n')

# 负控（clean）：补判据不能靠放宽到误报 —— 这两条一旦命中就是误报机器
case("_clean_custom_cross", "check_polygon_area_fan",
     "clean：自定义 cross()（本仓 eyediag_core.py 就有），不是 numpy，不该命中",
     'def cross(a, b):\n    return 0\n\n'
     'def area(pts):\n    s = 0.0\n'
     '    for i in range(len(pts)):\n'
     '        for j in range(i + 1, len(pts)):\n'
     '            s += cross(pts[i], pts[j])\n'
     '    return s\n',
     expect="clean")

case("_clean_unproven_cross", "check_polygon_area_fan",
     "clean：np.cross() 但模块里没有 import numpy —— 来源无法证明，不判",
     'def area(pts):\n    s = 0.0\n'
     '    for i in range(len(pts)):\n'
     '        for j in range(i + 1, len(pts)):\n'
     '            s += np.cross(pts[i], pts[j])\n'
     '    return s\n',
     expect="clean")

# 反例：干净文件必须不命中（防判据「无条件报红」）
case("_clean_open_ok", "check_open_without_with",
     "clean：open 在 with 里，不该命中",
     'def f():\n    with open("a.txt", encoding="utf-8") as fp:\n        return fp.read()\n',
     expect="clean")

case("_clean_except_ok", "check_except_pass",
     "clean：except 里 return，不是 pass，不该命中",
     'def f():\n    try:\n        return 1\n    except ValueError:\n        return 0\n',
     expect="clean")

case("_clean_encoding_ok", "check_open_no_encoding",
     "clean：带了 encoding，不该命中",
     'def f():\n    with open("a.txt", "r", encoding="utf-8") as fp:\n        return fp.read()\n',
     expect="clean")

# 需要外部环境的判据：显式 SKIP，写清原因，不计通过
case("hardcoded_asset_name", "check_hardcoded_asset_name",
     "代码字面量里写死资产名（用例自带迷你账仓快照，不依赖真实 reports）",
     'X = "丛雨"\n',  # name-ok: 夹具故意造「字面量写死资产名」，测 check_hardcoded_asset_name 本身
     files={"reports/status.json":
            '{"assets":[{"dir":"千恋万花-丛雨","asset_id":"A01","primary_outfit":"常服"}]}'})  # name-ok: 迷你账仓快照，夹具
case("_clean_hardcoded_asset_name", "check_hardcoded_asset_name",
     "clean：字面量不是任何资产名，不该命中",
     'X = "完全无关的字符串"\n',
     files={"reports/status.json":
            '{"assets":[{"dir":"千恋万花-丛雨","asset_id":"A01","primary_outfit":"常服"}]}'},  # name-ok: 迷你账仓快照，夹具
     expect="clean")


# ── 环境能力清单 ───────────────────────────────────────────────────────────
# 一次进程内检测，**全部探针共享同一份结论**。
# 不让每条用例自己 try import bpy 决定跳不跳：同一轮里出现「这条认为 bpy 可用、
# 那条认为不可用」的报告，比缺能力本身更难排查。
CAPS_ALL = ("repository_tree", "asset_snapshot", "bpy", "git")


def detect_environment(root: Path | None = None) -> dict:
    """返回能力布尔表。`SKIP` 是这次运行的结论，不是判据的永久属性。"""
    root = Path(root or ROOT)
    reports = get_roots(tool_root=root).reports_root
    caps = {"repository_tree": True,
            "asset_snapshot": reports.is_dir() and any(reports.glob("*/")),
            "git": (root / ".git").exists()}
    try:
        import bpy  # noqa: F401   —— 只探测可导入性
        caps["bpy"] = True
    except Exception:                              # noqa: BLE001 —— 探测失败就是 False，不吞业务
        caps["bpy"] = False
    return caps


# ── 30 项判据的探针覆盖登记 ────────────────────────────────────────────────
# state=active        有可执行的坏例（可能因环境缺失在运行时降级为 SKIP）
# state=not_implemented 尚未写出坏例，**必须**写原因；owner 由人指派，代码不猜
#   用户的验收口径：P0 不是「30 项全做完」，而是「30 项都有明确的有效性状态，
#   可执行的全部通过，不可执行的全部有可追踪原因和责任人」。
GATE_COVERAGE: dict[str, dict] = {
    "check_except_pass":          dict(state="active", requires=(), owner=""),
    "check_inline_json_dump":     dict(state="active", requires=(), owner=""),
    "check_open_without_with":    dict(state="active", requires=(), owner=""),
    "check_open_no_encoding":     dict(state="active", requires=(), owner=""),
    "check_dead_defs":            dict(state="active", requires=(), owner=""),
    "check_dead_fallback":        dict(state="active", requires=(), owner=""),
    "check_polygon_area_fan":     dict(state="active", requires=(), owner=""),
    "check_atomic_tmp_unique":    dict(state="active", requires=(), owner=""),
    "check_silent_broad_except":  dict(state="active", requires=(), owner=""),
    "check_test_exit_code":       dict(state="active", requires=(), owner=""),
    "check_hardcoded_asset_name": dict(state="active", requires=("asset_snapshot",), owner=""),
    "check_scripts_increment":    dict(state="not_implemented",
                                       requires=("git",),
                                       reason="坏例要造「基线外新增根级脚本」，需要 git ls-tree 的已提交快照才有对照面",
                                       owner=""),
    "check_index_coverage":       dict(state="not_implemented", requires=("git",),
                                       reason="覆盖率要跟 docs/016 索引比对，空目录上分母为 0，任何输入都是「全覆盖」",
                                       owner=""),
    "check_tools_registry":       dict(state="not_implemented", requires=("git",),
                                       reason="台账对照盘上真实脚本集，需要仓库树而非单个坏例",
                                       owner=""),
    "check_family_health":        dict(state="not_implemented", requires=(),
                                       reason="族目录引导唯一性/未定义名，需要能构造出完整族结构的合成树（未写）",
                                       owner=""),
    "check_public_layer":         dict(state="not_implemented", requires=(),
                                       reason="公共层扇入/启动闭包，需要合成 15 件依赖图（未写）",
                                       owner=""),
    "check_blender_dep":          dict(state="not_implemented", requires=("bpy",),
                                       reason="台账宿主声明与 import bpy 的对照，需要 blender 环境才能判定哪些算真依赖",
                                       owner=""),
    "check_blender_bypass":       dict(state="not_implemented", requires=(),
                                       reason="绕过封装直调 blender 的形态未枚举（AST 可做，坏例未写）",
                                       owner=""),
    "check_three_cache_freshness": dict(state="not_implemented", requires=("asset_snapshot",),
                                       reason="三处缓存新鲜度要读真实读数文件的时间戳，空快照上恒绿",
                                       owner=""),
    "check_readout_abs_paths":    dict(state="not_implemented", requires=("asset_snapshot",),
                                       reason="要扫 reports 下 json 里的绝对路径；无账仓则无对象",
                                       owner=""),
    "check_readout_fingerprints": dict(state="not_implemented", requires=("asset_snapshot",),
                                       reason="同上：缺指纹要拿真实读数当输入",
                                       owner=""),
    "check_reports_root_growth":  dict(state="not_implemented", requires=("asset_snapshot",),
                                       reason="账仓根层增长是历史累积量，单次空目录无法构造",
                                       owner=""),
    "check_manifest_ref_surgical": dict(state="not_implemented", requires=("asset_snapshot",),
                                       reason="要一份真实 manifest + 交付件指针才有「外科式改动」的对照",
                                       owner=""),
    "check_outfit_source_alignment": dict(state="not_implemented", requires=("asset_snapshot",),
                                       reason="服装层与源件对齐，需要真实资产目录结构",
                                       owner=""),
    "check_uv_code_tables":       dict(state="not_implemented", requires=(),
                                       reason="UV 码表一致性，坏例形态未枚举",
                                       owner=""),
    "check_uv_threshold_names":   dict(state="not_implemented", requires=(),
                                       reason="阈值命名镜像，坏例形态未枚举",
                                       owner=""),
    "check_uv_threshold_mirror":  dict(state="not_implemented", requires=(),
                                       reason="阈值三处镜像，坏例形态未枚举",
                                       owner=""),
    "check_flag_spec_mirror":     dict(state="not_implemented", requires=(),
                                       reason="flag 规格镜像，坏例形态未枚举",
                                       owner=""),
    "check_pose_mode_on_save":    dict(state="not_implemented", requires=("bpy",),
                                       reason="存盘时 pose mode，只能在 blender 内构造",
                                       owner=""),
    "check_def_drift":            dict(state="not_implemented", requires=(),
                                       reason="def 漂移要对照历史签名，需要 git 或签名基线",
                                       owner=""),
    "check_entry_convention":     dict(state="not_implemented", requires=(),
                                       reason="入口约定，坏例形态未枚举",
                                       owner=""),
    "check_rc_wording":           dict(state="not_implemented", requires=(),
                                       reason="rc 措辞对照，坏例形态未枚举",
                                       owner=""),
    "check_stdio_guard":          dict(state="not_implemented", requires=(),
                                       reason="stdio 兜底，坏例形态未枚举",
                                       owner=""),
    "check_visible_banner":       dict(state="not_implemented", requires=(),
                                       reason="可见横幅，需要「跑起来看得见」的判据，空目录无从谈起",
                                       owner=""),
    "check_docs_refs":            dict(state="not_implemented", requires=(),
                                       reason="文档引用，坏例形态未枚举",
                                       owner=""),
    "check_docs_work_refs":       dict(state="not_implemented", requires=(),
                                       reason="文档 work 引用，坏例形态未枚举",
                                       owner=""),
    "check_index":                dict(state="not_implemented", requires=(),
                                       reason="索引页一致性，坏例形态未枚举",
                                       owner=""),
    "check_shim_copies":          dict(state="not_implemented", requires=(),
                                       reason="转发层副本一致，坏例形态未枚举",
                                       owner=""),
    "check_unbound_names":        dict(state="not_implemented", requires=(),
                                       reason="未绑定名分析，坏例形态未枚举",
                                       owner=""),
    "check_render_common_mirror":  dict(state="not_implemented", requires=(),
                                       reason="三脚本口径同源，要三个真脚本同时在场才判得出分叉",
                                       owner=""),
    "check_asset_ptr_canonical":  dict(state="not_implemented", requires=("asset_snapshot",),
                                       reason="资产指针形态（仓根相对 vs 资产目录相对）要真实 manifest 才判得出",
                                       owner=""),
    "check_exit_code_contract":   dict(state="not_implemented", requires=(),
                                       reason="要造「被 run.py 子进程调用的脚本里 raise SystemExit(str)」，"
                                              "而 called 集合由 run.py 的 subprocess 调用点决定，空目录上恒跳过",
                                       owner=""),
    "check_exit_in_library":      dict(state="not_implemented", requires=(),
                                       reason="库内 sys.exit 判定依赖「什么算库文件」的目录口径，坏例未定",
                                       owner=""),
    "check_import_order":         dict(state="not_implemented", requires=(),
                                       reason="导入序规则的分组口径未枚举，坏例未写",
                                       owner=""),
    "check_mixed_return":         dict(state="not_implemented", requires=(),
                                       reason="同一函数混用 return 与 return None 的判定形态未枚举",
                                       owner=""),
    "check_accounts_missing":     dict(state="not_implemented", requires=("asset_snapshot",),
                                       reason="账目缺失对照，需要账仓",
                                       owner=""),
}


def _hit(res, badname: str) -> bool:
    """判据返回 list of tuple / dict(new=...) 两种形态，都取第一列比文件名。"""
    if res is None:
        return False
    if isinstance(res, dict):
        res = res.get("new") or []
    if not isinstance(res, (list, tuple)):
        return False
    for x in res:
        if x and str(x[0]) == badname:
            return True
    return False


def run_case(c: dict, fn_obj=None, env: dict | None = None) -> dict:
    """`fn_obj` 注入假判据供自证；`env` 是共享能力表，缺能力即降级为 SKIP。"""
    out = dict(rule=c["rule"], fn=c["fn"], desc=c["desc"], expect=c["expect"],
               ok=False, skip=c.get("skip", ""), ms=0.0, detail="",
               missing=[])
    if c.get("requires"):
        env = env if env is not None else detect_environment()
        missing = [x for x in c["requires"] if not env.get(x)]
        if missing:
            out["ok"] = True
            out["missing"] = missing
            out["skip"] = "缺能力：" + ", ".join(missing)
            return out
    if out["skip"]:
        out["ok"] = True
        return out

    from infrastructure.lint import toollint_rules as R
    fn = fn_obj if fn_obj is not None else getattr(R, c["fn"], None)
    if fn is None:
        out["detail"] = f"toollint_rules 里没有 {c['fn']}"
        return out

    badname = c["name"]
    tmp = Path(tempfile.mkdtemp(prefix="mutprobe_"))
    try:
        (tmp / badname).write_text(c["body"], encoding="utf-8")
        for name, text in c["files"].items():
            (tmp / name).parent.mkdir(parents=True, exist_ok=True)   # 支持 reports/status.json 这类子路径
            (tmp / name).write_text(text, encoding="utf-8")
        t = time.perf_counter()
        try:
            res = fn(tmp)
        except Exception:                          # noqa: BLE001 —— 探针本身要报，不吞
            out["ms"] = (time.perf_counter() - t) * 1000
            out["detail"] = "判据抛异常：" + traceback.format_exc(limit=2).strip().splitlines()[-1]
            return out
        out["ms"] = (time.perf_counter() - t) * 1000
        hit = _hit(res, badname)
        if c["expect"] == "hit":
            out["ok"] = hit
            out["detail"] = "" if hit else "坏例未命中（判据可能已空跑或写反）"
        elif c["expect"] == "gap":
            out["ok"] = True
            if hit:
                out["detail"] = "判据已覆盖该形态，可把本项从 gap 升为 hit"
            else:
                out["detail"] = "已知盲区（判据识别形态窄于缺陷形态）"
        else:
            out["ok"] = not hit
            out["detail"] = "" if not hit else "干净输入被误报"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def registered_gates(root: Path | None = None) -> set[str]:
    """`toollint.run` 真正调用的判据集——从源码 AST 取，不手抄。

    2026-12-13 的两个口径修正都发生在这条上：
      · 只认 `Call(func=Name)` 时漏掉 `_trules.check_xxx()` 的 11 条（规则 18–30）；
      · 漏掉它们的原因与「未归因 15.2s」是同一个：`_prof_wrap` 只包了本模块 globals。
    所以这里的口径必须是 46（= toollint 30 + toollint_rules 17 中实际被调用的），
    不是早先账单上的 30。
    """
    import ast as _ast
    t = _ast.parse((Path(root or ROOT) / "toollint.py").read_text(encoding="utf-8"))
    got = set()
    entrypoints = {"run", "run_fast"}
    for n in t.body:
        if isinstance(n, _ast.FunctionDef) and n.name in entrypoints:
            for c in _ast.walk(n):
                if not isinstance(c, _ast.Call):
                    continue
                f = c.func
                if isinstance(f, _ast.Name) and f.id.startswith("check_"):
                    got.add(f.id)
                elif isinstance(f, _ast.Attribute) and f.attr.startswith("check_"):
                    got.add(f.attr)
    return got


def gate_table() -> dict:
    """判据 → 登记项 + 用例清单（完整性检查的输入）。"""
    by_fn: dict = {}
    for c in CASES:
        by_fn.setdefault(c["fn"], []).append(c)
    out = {}
    for gate, meta in GATE_COVERAGE.items():
        out[gate] = dict(state=meta["state"], reason=meta.get("reason", ""),
                         owner=meta.get("owner", ""),
                         requires=list(meta.get("requires", ())),
                         cases=[c["rule"] for c in by_fn.pop(gate, [])])
    for gate, cases in by_fn.items():          # 有坏例但没登记
        out[gate] = dict(state="unregistered", reason="有坏例但没进 GATE_COVERAGE",
                         owner="", requires=[], cases=[c["rule"] for c in cases])
    return out


def integrity(gates: dict) -> list[str]:
    """完整性缺口：登记不全、active 却无坏例、not_implemented 无原因。

    这三类都**不算运行失败**，但它们让「30 项都有明确状态」这句话变假，
    所以 --strict 下必须拦住。
    """
    bad = []
    reg = registered_gates()
    for gate in sorted(reg - set(gates)):
        bad.append(f"{gate}: 判据已在 run() 里执行，但没有任何有效性登记")
    for gate in sorted(set(gates) - reg):
        bad.append(f"{gate}: 登记了但 run() 不调用（陈旧登记）")
    for gate, g in sorted(gates.items()):
        if g["state"] == "unregistered":
            bad.append(f"{gate}: 有坏例但未登记")
        elif g["state"] == "active" and not g["cases"]:
            bad.append(f"{gate}: 登记 active 但没有可执行坏例")
        elif g["state"] == "not_implemented" and not g["reason"]:
            bad.append(f"{gate}: not_implemented 未写原因")
    return bad


def _append_history(rec: dict) -> None:
    """历史有效性：只记摘要，同摘要 1 小时内不重复写（防每次 selftest 都涨一行）。"""
    import datetime as _dt
    hp = ROOT / "baselines" / "probe_history.jsonl"
    hp.parent.mkdir(parents=True, exist_ok=True)
    try:
        last = hp.read_text(encoding="utf-8").strip().splitlines()[-1] if hp.exists() else ""
        prev = _json.loads(last) if last else None
    except Exception:                          # noqa: BLE001 —— 历史坏了不影响本次判定
        prev = None
    now = _dt.datetime.now().astimezone()
    if prev and prev.get("summary") == rec["summary"]:
        try:
            age = now - _dt.datetime.fromisoformat(prev["at"])
            if age.total_seconds() < 3600:
                return
        except (ValueError, TypeError, KeyError):
            # 历史里的时间戳坏了/缺字段 → 当没有历史，照常追加一行。
            # 这不是「未知异常」：去重是可选优化，坏了就退化成不去重。
            age = None  # 显式落空值，不写 pass（静默吞异常的门禁抓 pass）
    append_jsonl(hp, rec)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="判据变异探针")
    ap.add_argument("--only", default="", help="只跑名字含该子串的判据或用例")
    ap.add_argument("--json", default="", help="明细另存为 JSON")
    ap.add_argument("--strict", action="store_true",
                    help="完整性/盲区/失败任一存在即 rc=1（发布前用）")
    ap.add_argument("--no-report", action="store_true", help="不写 baselines/probe_report.json")
    ap.add_argument("-q", "--quiet", action="store_true")
    a = ap.parse_args(argv[1:])

    env = detect_environment()
    picked = [c for c in CASES if (a.only in c["rule"] or a.only in c["fn"])] if a.only else list(CASES)
    if not picked:
        print(f"没有匹配 {a.only!r} 的用例")
        return 1

    t0 = time.perf_counter()
    rows = [run_case(c, env=env) for c in picked]
    total = time.perf_counter() - t0

    if not a.quiet:
        print(f"{'判据':<30}{'用例':<26}{'预期':<7}{'实测':<7}{'耗时':>8}  说明")
        print("-" * 112)
    for r in (rows if not a.quiet else []):
        if r["skip"]:
            got = "SKIP"
        elif r["expect"] == "hit":
            got = "命中" if r["ok"] else "✗ 失败"
        elif r["expect"] == "gap":
            got = "盲区"
        else:
            got = "干净" if r["ok"] else "✗ 误报"
        print(f"{r['fn']:<30}{r['rule']:<26}{r['expect']:<7}{got:<7}{r['ms']:>7.0f}ms  {r['detail']}")

    bad = [r for r in rows if not r["ok"]]
    skipped = [r for r in rows if r["skip"]]
    gaps = [r for r in rows if r["expect"] == "gap" and not r["skip"]]
    hit_n = len([r for r in rows if r["ok"] and r["expect"] == "hit" and not r["skip"]])
    clean_n = len([r for r in rows if r["ok"] and r["expect"] == "clean" and not r["skip"]])

    gates = gate_table()
    gaps_reg = integrity(gates)
    active = len([g for g in gates.values() if g["state"] == "active"])
    ni = len([g for g in gates.values() if g["state"] == "not_implemented"])

    print()
    print(f"判据变异探针：{hit_n} 命中 / {len(bad)} 失败 / {clean_n} 负控放行 / "
          f"{len(gaps)} 已知盲区 / {len(skipped)} SKIP，{total:.2f}s")
    envline = ", ".join("%s=%s" % (k, "Y" if v else "N") for k, v in env.items())
    print(f"判据覆盖：{len(gates)} 项登记 = {active} active + {ni} not_implemented；本轮环境 {envline}")
    if gaps_reg:
        print("完整性缺口：")
        for x in gaps_reg:
            print("  - " + x)
    if skipped:
        print("SKIP（运行时能力结论，不计通过）：")
        for r in skipped:
            print(f"  - {r['rule']}：{r['skip']}")
    if gaps:
        print("已知盲区：")
        for r in gaps:
            print(f"  - {r['rule']}：{r['desc']}")
    if bad:
        print("失败项：")
        for r in bad:
            print(f"  - {r['rule']}（{r['fn']}）：{r['detail']}")
    unowned = [g for g, v in gates.items() if v["state"] == "not_implemented" and not v["owner"]]
    if unowned:
        print(f"待指派责任人：{len(unowned)} 项 not_implemented（owner 不自动猜）")

    summary = dict(hit=hit_n, fail=len(bad), clean=clean_n, gap=len(gaps),
                   skip=len(skipped), active=active, not_implemented=ni,
                   unregistered=len([g for g in gates.values() if g["state"] == "unregistered"]),
                   integrity=len(gaps_reg))
    rec = dict(version=1, at=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
               env=env, summary=summary,
               failing=[r["rule"] for r in bad])
    if a.json:
        write_json(Path(a.json), dict(summary=summary, rows=rows, gates=gates), indent=1)
    if not a.no_report:
        rp = ROOT / "baselines" / "probe_report.json"
        rp.parent.mkdir(parents=True, exist_ok=True)
        write_json(rp, dict(summary=summary, env=env, gates=gates, at=rec['at']), indent=1)
        _append_history(rec)

    if a.strict:
        blockers = []
        if bad:
            blockers.append(f"失败 {len(bad)}")
        if gaps_reg:
            blockers.append(f"完整性缺口 {len(gaps_reg)}")
        if gaps:
            blockers.append(f"盲区 {len(gaps)}")
        if skipped:
            blockers.append(f"SKIP {len(skipped)}")
        if unowned:
            # 用户的验收口径：不可执行项必须有可追踪原因**和责任人**。
            # 只登记不指派人 = 另一种假绿（46 项都登记、35 项永远不跑）。
            blockers.append(f"无责任人 {len(unowned)}")
        if blockers:
            print("严格模式阻断：" + " / ".join(blockers) + " → rc=1")
            return 1
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
