# -*- coding: utf-8 -*-
"""test_verdict_map.py — 六档 QA 结论映射的现状快照（纯 stdlib，不开 Blender）

钉住 docs/1157 的底线：
  1. L0 contract 的 warning/report-only 不冒充 pass；
  2. L1 selfcheck 的 untested / INPUT_ERROR 不冒充 pass；
  3. gate rc 的 2/崩溃/超时归 input_error，不冒充资产失败；
  4. W0 的 Check1/Check2 分档；
  5. scope 缺字段硬报错。
"""
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from tools.gate import verdict_map as V  # noqa: E402

FAILS = []
N = [0]


def check(name, got, want):
    N[0] += 1
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def main():
    # 1. L0 contract：blocking / warning / report-only
    check("contract-clean", V.from_contract({"blocking": [], "warning": []}), "pass")
    check("contract-warn", V.from_contract({"blocking": [], "warning": ["islands"]}),
          "conditional pass")
    check("contract-fail", V.from_contract({"blocking": ["zero_area"], "warning": []}), "fail")
    check("contract-report-only",
          V.from_contract({"blocking": ["zero_area"], "warning": [], "report_only": True}),
          "conditional pass")
    check("contract-bad", V.from_contract({}), "input_error")

    # 2. L1 selfcheck：PASS / FAIL / UNTESTED / error
    check("view-pass", V.from_view({"verdict": "PASS", "n_fail": 0, "n_untested": 0}), "pass")
    check("view-fail", V.from_view({"verdict": "FAIL", "n_fail": 1}), "fail")
    check("view-untested", V.from_view({"verdict": "UNTESTED", "n_untested": 1}), "untested")
    check("view-error", V.from_view({"error": "empty foreground"}), "input_error")
    check("view-input-text", V.from_view({"verdict": "UNTESTED"}, text="INPUT_ERROR no files"),
          "input_error")
    check("view-rc2-fallback", V.from_view({"foo": 1}, rc=2), "untested")
    check("view-rc0-empty", V.from_view({}, rc=0), "input_error")

    # 3. gate rc：0/1/2/97/124
    check("gate-ok", V.from_gate(0), "pass")
    check("gate-asset-fail", V.from_gate(1), "fail")
    check("gate-crash", V.from_gate(2, "Traceback (most recent call last)"), "input_error")
    check("gate-timeout", V.from_gate(124), "input_error")
    check("gate-untested", V.from_gate(2, "SELFCHECK UNTESTED"), "untested")

    # 4. suite：critical FAIL / advisory WARN / CRASH
    check("suite-clean", V.from_suite({"stages": [
        {"id": "contract", "level": "critical", "verdict": "OK"}]}), "pass")
    check("suite-critical", V.from_suite({"stages": [
        {"id": "contract", "level": "critical", "verdict": "FAIL"}]}), "fail")
    check("suite-advisory", V.from_suite({"stages": [
        {"id": "contract", "level": "critical", "verdict": "OK"},
        {"id": "weights", "level": "advisory", "verdict": "WARN"}]}), "conditional pass")
    check("suite-crash", V.from_suite({"stages": [
        {"id": "contract", "level": "critical", "verdict": "CRASH"}]}), "input_error")

    # 5. W0 三态
    check("w0-pass", V.from_w0({"verdict": "W0-Pass"}), "pass")
    check("w0-check1", V.from_w0({"verdict": "W0-Fail-Check1"}), "conditional pass")
    check("w0-check2", V.from_w0({"verdict": "W0-Fail-Check2"}), "fail")
    check("w0-untested", V.from_w0({"verdict": "UNTESTED"}), "untested")

    # 6. scope 硬校验
    complete = {"asset": "B1", "views_sha256": "abc", "date": "2026-12-08"}
    check("scope-ok", V.validate_scope(complete, "view")["asset"], "B1")
    try:
        V.validate_scope({"asset": "B1"}, "view")
    except ValueError as e:
        check("scope-missing", "views_sha256" in str(e), True)
    else:
        check("scope-missing", "no raise", "ValueError")

    # 7. make_conclusion 输出六档 + scope + 正向句
    c = V.make_conclusion("view_selfcheck", {"verdict": "UNTESTED", "n_untested": 1},
                          rc=2, scope=complete, next_level="L2 语义复核")
    check("conclusion-verdict", c["qa_verdict"], "untested")
    check("conclusion-source", c["source"], "view")
    check("conclusion-positive-has-next", "L2" in c["positive"], True)
    check("conclusion-scope", c["scope"]["views_sha256"], "abc")

    # 8. 影子 rc 预测：只算，不改调用方 rc
    check("shadow-untested", V.projected_rc("untested"), 0)
    check("shadow-input", V.projected_rc("input_error"), 2)
    check("shadow-fail", V.projected_rc("fail"), 1)
    check("shadow-cond", V.projected_rc("conditional pass"), 0)
    check("shadow-line-no-mutation", "old_rc=3" in V.shadow_line("bind_flow", 3, "untested"), True)
    check("shadow-line-new-rc", "新策略 rc=0" in V.shadow_line("bind_flow", 3, "untested"), True)

    # 9. scope 分级告警：缺字段 WARN，格式坏 ERROR（都不阻断）
    issues = V.scope_issues({"asset": "B1", "date": "2026-12-08"}, "contract")
    check("scope-warn-missing", any(i["level"] == "WARN_MISSING_SCOPE" and i["key"] == "asset_sha256"
                                    for i in issues), True)
    bad = V.scope_issues({"asset": "B1", "asset_sha256": "bad", "date": "2026-12-08"}, "contract")
    check("scope-error-format", any(i["level"] == "ERROR_INVALID_SCOPE" for i in bad), True)
    good = V.scope_issues({"asset": "B1", "asset_sha256": "a" * 64, "date": "2026-12-08"}, "contract")
    check("scope-good", good, [])

    # 10. Reporter scope：文件名 + sha256 + 日期
    with tempfile.NamedTemporaryFile(delete=False) as f:
        f.write(b"scope-test")
        path = f.name
    try:
        scope = V.file_scope(path)
        check("scope-file-asset", scope["asset"], Path(path).name)
        check("scope-file-sha-len", len(scope["asset_sha256"]), 64)
        check("scope-file-date", len(scope["date"]), 10)
    finally:
        Path(path).unlink(missing_ok=True)

    # 11. bind_flow 的所有 main() 出口都收口到 _flow_exit/_flow_rc
    body = (HERE / "bind/bind_flow.py").read_text(encoding="utf-8").split("def main(", 1)[1]
    body = body.split('if __name__', 1)[0]
    raw_returns = re.findall(r"return\s+(?:0|1|2|rc)\b", body)
    check("bind-flow-raw-returns", raw_returns, [])
    check("bind-flow-exit-count", body.count("_flow_exit(") >= 10, True)

    # 12. 未知来源 / 未知 verdict 不默认 pass
    check("unknown-source", V.normalize("mystery", {}), "input_error")
    try:
        V.positive_sentence("green")
    except ValueError:
        check("unknown-verdict", "raises", "raises")
    else:
        check("unknown-verdict", "no raise", "ValueError")

    # 13. bind 族判词规范化：影子日志/聚合层拿到这些值不许 ValueError（2026-12-19）
    for raw, want in (("UNTESTED", "untested"),
                      ("PASS_WITH_LIMITS", "conditional pass"),
                      ("SKIP_NO_DEFORM", "na"),
                      ("SKIP_NO_BONE", "na"),
                      ("PRIORITY_OK", "pass"),
                      ("PRIORITY_NEEDS_SPLIT", "conditional pass"),
                      ("PRIORITY_BLOCKED", "fail"),
                      ("PRIORITY_FAIL", "fail"),
                      ("PRIORITY_UNTESTED", "untested")):
        check("canon-" + raw, V.canonical_verdict(raw), want)
        try:
            V.shadow_line("bind_flow:test", 1, raw)
        except ValueError as e:
            check("shadow-" + raw, "ValueError: %s" % e, "no raise")

    if FAILS:
        print("VERDICT_MAP FAIL %d/%d" % (len(FAILS), N[0]))
        for f in FAILS:
            print("  ×", f)
        return 1
    print("VERDICT_MAP OK (%d/%d)" % (N[0], N[0]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
