// Presentation only: a formal report, its evidence and a local trial have distinct states.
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
const descriptions = new Map([
  ["SELF_INTERSECT", {label:"深穿",title:"深穿阻断",cta:"查看深穿证据"}],
  ["WELD_STUCK", {label:"焊接",title:"焊接未收敛",cta:"查看焊接证据"}],
  ["DUP_SHELL", {label:"重复壳",title:"重复壳阻断",cta:"查看重复壳记录"}],
  ["STRUCT_PARTS_PRESENT", {label:"部件齐全",title:"部件齐全",cta:"查看结构记录"}],
  ["STRUCT_HAND_COUNT", {label:"手指数",title:"手指数",cta:"查看结构记录"}],
  ["STRUCT_HAND_SPLIT", {label:"指间分离",title:"指间分离",cta:"查看结构记录"}],
]);
export const strongest=(r)=>{
  const measured=Object.entries(r.checks).filter(([,c])=>c.exec==="OK"&&c.level==="BLOCKED");
  return ["SELF_INTERSECT","WELD_STUCK"].find(code=>measured.some(([k])=>k===code))
    ?? measured[0]?.[0] ?? "report";
};
export function finding(code){
  if(code==="report")return {label:"报告",title:"没有已执行的阻断项可作为主项",cta:"查看报告证据"};
  return descriptions.get(code)??{label:code,title:code,cta:"查看报告记录"};
}
export const hasFinding=(r,code)=>code!=="UV_ABSENT"&&Object.hasOwn(r.checks,code);

// Browser UV trials never provide a G1 verdict or location on a G1 report.
export function trialStatus(trial, lang){
  const labels=trial?.accepted===true?["Local trial accepted","本地试算通过"]:
    trial?.accepted===false?["Local trial rejected","本地试算拒绝"]:
    ["Local trial unchecked","本地试算未计算"];
  return (labels[lang]??labels[0])+(trial?.accepted===false?" ("+trial.reasons.join(", ")+")":"");
}
