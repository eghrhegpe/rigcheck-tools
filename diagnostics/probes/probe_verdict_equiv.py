# -*- coding: utf-8 -*-
"""B4 第一步的等价性探针：`core/verdict.py` 的出口与词表。

证三件事：
  1. **词表只有一份**：`verdict_map.VERDICTS is core.verdict.VERDICTS`（对象同一，不是内容相等）；
     且 `test_verdict_map.py` 47 项仍全绿
  2. **退出码不新造**：`core.verdict.RC` 与 `gate_rc` 的 rc→标签互相自洽
     （0=ok / 1=asset_fail / 2=未测或输入错，不把 2 再拆细——拆了老 `if rc == 2` 就全失效）
  3. **老输出不动，只加末行**：三个已迁移探针仍打原 `VERDICT …` 行，末行多一条 `RESULT {json}`，
     退出码与迁移前一致

用法：python3 probe_verdict_equiv.py      （纯 python，不需要 Blender）
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))))  # noqa: E402
from proc_io import run_capture  # noqa: E402

from pathlib import Path
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from core import verdict as V       # noqa: E402
from tools.gate import gate_rc                      # noqa: E402
from tools.gate import verdict_map                  # noqa: E402

fails = []


def ck(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("  " + detail if detail else ""))
    if not ok:
        fails.append(name)


def probe_vocab():
    ck("词表对象同一（verdict_map ← core.verdict）", verdict_map.VERDICTS is V.VERDICTS,
       "%d 档" % len(V.VERDICTS))
    ck("六档名字未改", V.VERDICTS == ("pass", "conditional pass", "untested", "na",
                                    "fail", "input_error"))
    out = run_capture([sys.executable, "test_verdict_map.py"], cwd=ROOT).stdout
    ck("test_verdict_map 仍全绿", "47/47" in out, out.strip().splitlines()[-1] if out.strip() else "")


def probe_rc():
    # 与 gate_rc 的交叉校验：只校 rc 能直接确定的那几个
    ck("pass → rc 0 → gate_rc ok",
       V.rc_of("pass") == 0 and gate_rc.classify(0) == "ok")
    ck("fail → rc 1 → gate_rc asset_fail",
       V.rc_of("fail") == 1 and gate_rc.classify(1) == "asset_fail")
    ck("untested / input_error 都是 2（不拆细）",
       V.rc_of("untested") == 2 and V.rc_of("input_error") == 2)
    ck("conditional pass / na 不阻断（rc 0）",
       V.rc_of("conditional pass") == 0 and V.rc_of("na") == 0)
    try:
        V.rc_of("SKIP")
    except ValueError:
        ck("未知判决直接报错（不静默 0）", True)
    else:
        ck("未知判决直接报错（不静默 0）", False, "SKIP 被接受了")


def probe_emit():
    import io
    buf = io.StringIO()
    rc = V.emit("fail", buf, scope={"asset": "v8"}, failed=["x"])
    got = buf.getvalue()
    ck("emit 返回值 = rc_of", rc == 1, str(rc))
    lines = [ln for ln in got.splitlines() if ln.strip()]
    ck("emit 只写一行以 RESULT 开头", len(lines) == 1 and lines[0].startswith("RESULT "))
    payload = json.loads(lines[0][len("RESULT "):])
    ck("payload 带 verdict/rc/自定义字段",
       payload["verdict"] == "fail" and payload["rc"] == 1 and payload["failed"] == ["x"])
    ck("parse 能读回", V.parse(got) == "fail")
    ck("parse 对老输出返回 None", V.parse("VERDICT PASS\n") is None)
    ck("parse 取最后一条", V.parse(V.line("pass") + "\n" + V.line("fail")) == "fail")
    # verdict 是形参名，重复传在调用层就 TypeError；rc 是本函数自己拦的 ValueError
    caught = []
    for call in (lambda: V.line("pass", verdict="fail"), lambda: V.line("pass", rc=0)):
        try:
            call()
        except (ValueError, TypeError):
            caught.append(True)
    ck("verdict/rc 字段不许覆盖", len(caught) == 2)


PROBES = ("diagnostics/probes/probe_batch9_equiv.py", "diagnostics/probes/probe_batch10_equiv.py", "diagnostics/probes/probe_batch11_equiv.py")


def probe_migrated():
    for f in PROBES:
        s = Path(os.path.join(ROOT, f)).read_text(encoding="utf-8")
        ck(f + " 保留老 VERDICT 行", 'print("VERDICT"' in s)
        ck(f + " 末行由 emit 出", "raise SystemExit(emit(" in s)
    for f in ("diagnostics/probes/probe_batch9_equiv.py", "diagnostics/probes/probe_batch11_equiv.py"):     # 纯 python，能直接跑
        p = run_capture([sys.executable, f], cwd=ROOT)
        last = [ln for ln in p.stdout.splitlines() if ln.strip()][-1]
        ok = last.startswith("RESULT ") and json.loads(last[7:])["verdict"] == "pass" and p.returncode == 0
        ck(f + " 跑完 rc=0 且末行 RESULT pass", ok, last[:60])


if __name__ == "__main__":
    probe_vocab()
    probe_rc()
    probe_emit()
    probe_migrated()
    print("VERDICT", "PASS" if not fails else "FAIL", fails)
    from core.verdict import emit
    raise SystemExit(emit("pass" if not fails else "fail", failed=fails))
