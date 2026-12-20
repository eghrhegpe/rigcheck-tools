// Read-only presentation of G1 report fields; never recalculate the historical gate.
const outcomes = new Map([
  ["BLOCKED", {text:"已阻断",tone:"blocked"}],
  ["PASS", {text:"通过",tone:"pass"}],
  ["PASS_WITH_LIMITS", {text:"带限制通过",tone:"limited"}],
  ["UNVERIFIED", {text:"未验证",tone:"neutral"}],
]);
const executions = new Map([
  ["OK", {text:"已执行",tone:"measured"}],
  ["SKIPPED", {text:"已跳过",tone:"neutral"}],
  ["UNVERIFIED", {text:"未验证",tone:"neutral"}],
]);
const unavailable={text:"未记录",tone:"neutral"};
export const result=(value)=>outcomes.get(value)??unavailable;
export const execution=(value)=>executions.get(value)??unavailable;
export const primaryEvidence=(code, state)=>code==="report"?null:execution(state);
export const strongest=(r)=>["SELF_INTERSECT","WELD_STUCK"]
  .find(c=>r.checks[c]?.exec==="OK"&&r.checks[c].level==="BLOCKED")??"report";
export function finding(code){
  if(code==="SELF_INTERSECT")return {title:"深穿阻断",cta:"查看深穿证据"};
  if(code==="WELD_STUCK")return {title:"焊接未收敛",cta:"查看焊接证据"};
  return {title:"没有可直接定位的阻断项",cta:"查看报告证据"};
}
