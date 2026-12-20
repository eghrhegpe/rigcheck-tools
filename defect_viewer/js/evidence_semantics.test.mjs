import assert from "node:assert/strict";
import test from "node:test";
import {execution, finding, hasFinding, result, trialStatus} from "./evidence_semantics.mjs";

test("no result or skipped execution cannot become a passing report", () => {
  assert.equal(result("BLOCKED").tone,"blocked");
  assert.equal(execution("SKIPPED").text,"已跳过");
  assert.equal(execution("UNVERIFIED").text,"未验证");
  assert.equal(finding("FUTURE_CODE").label,"FUTURE_CODE");
  assert.equal(hasFinding({checks:{}},"constructor"),false);
});

test("Playground trial states never borrow a formal verdict", () => {
  assert.equal(trialStatus({accepted:true},1),"本地试算通过");
  assert.equal(trialStatus({accepted:false,reasons:["overlap"]},0),"Local trial rejected (overlap)");
  assert.equal(trialStatus(null,1),"本地试算未计算");
  assert.equal(trialStatus({verdict:"PASS"},1),"本地试算未计算");
});
