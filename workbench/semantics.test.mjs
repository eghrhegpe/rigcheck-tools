import test from "node:test";
import assert from "node:assert/strict";
import {result, execution, finding, strongest, primaryEvidence} from "./semantics.mjs";

test("historical verdict does not come from evidence availability", () => {
  assert.deepEqual(result("BLOCKED"), {text:"已阻断",tone:"blocked"});
  for (const invalid of [null,undefined,"future","__proto__"]) {
    assert.deepEqual(result(invalid), {text:"未记录",tone:"neutral"});
  }
});
test("skipped/unknown cannot masquerade as measured blockers", () => {
  assert.equal(execution("SKIPPED").text,"已跳过");
  assert.equal(execution("UNVERIFIED").text,"未验证");
  assert.equal(execution(null).text,"未记录");
  assert.equal(execution("OK").text,"已执行");
  const r={checks:{SELF_INTERSECT:{level:"BLOCKED",exec:"UNVERIFIED"},WELD_STUCK:{level:"BLOCKED",exec:"OK"}}};
  assert.equal(strongest(r),"WELD_STUCK");
  assert.equal(finding(strongest(r)).cta,"查看焊接证据");
  r.checks.SELF_INTERSECT.exec="OK";
  assert.equal(finding(strongest(r)).cta,"查看深穿证据");
  r.checks.WELD_STUCK.exec="SKIPPED";
  r.checks.SELF_INTERSECT.exec=null;
  assert.equal(strongest(r),"report");
});

test("a report-level fallback is not an unrecorded finding", () => {
  assert.equal(primaryEvidence("report", null), null);
  assert.equal(primaryEvidence("WELD_STUCK", "OK").text, "已执行");
});
