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

// A cross-view reference carries only the identity of an already recorded finding.
const validRefId = id => typeof id === "string" && /^[a-f0-9]{64}$/.test(id);
const pathPieces = s => typeof s === "string" && s.length<=768 && s.split("/").every(
  p => p && p!=="." && p!==".." && !/[\\\u0000-\u001f]/.test(p));
const validModel = s => pathPieces(s) && /\.(obj|glb)$/i.test(s);
const validAsset = s => pathPieces(s) && !s.includes("/");
export function workbenchViewerRef(r, code){
  const ref=r.evidence_ref;
  if(code!=="SELF_INTERSECT" || ref?.v!==1 || ref.asset!==r.asset ||
     !validRefId(ref.id)||!validAsset(ref.asset)||!validModel(ref.model))return null;
  const url=new URL("http://127.0.0.1:8123/");
  url.search=new URLSearchParams({g1ref:ref.id,asset:ref.asset,model_ref:ref.model,tab:"variant",vtab:"3d"}).toString();
  return url;
}
export function readViewerRef(params){
  if(!params.has("g1ref"))return null;
  const one=k=>params.getAll(k).length===1?params.get(k):null;
  const id=one("g1ref"),asset=one("asset"),model=one("model_ref");
  return validRefId(id)&&validAsset(asset)&&validModel(model)?{id,asset,model}:{invalid:true};
}

export function evidenceCardModel({asset,code,level,exec,location}){
  const verdict=result(level), run=execution(exec);
  const verified=exec==="OK"&&location==="verified";
  const handoff=exec==="OK"&&location==="handoff";
  return {
    title:[asset,finding(code).label].filter(Boolean).join(" · "),
    fields:[
      {text:"报告分项："+verdict.text,tone:verdict.tone},
      {text:"报告检测："+run.text,tone:run.tone},
      {text:"本机定位："+(verified?"同版已核验":handoff?"待核验":"不可定位"),tone:verified?"measured":"neutral"},
    ],
    action:verified?"定位":handoff?"在 Viewer 核对":null,
  };
}

export function g1CardReadout({detail,evidence,exec,verifiedFaces=null}){
  const summary=typeof detail==="string"?detail.trim().split(/；(?:已见)?分档：/,1)[0]:"";
  return {
    report:summary?"报告读数："+summary:null,
    samples:exec==="OK"&&Array.isArray(evidence)&&evidence.length?"报告保留样本："+evidence.length+" 条":null,
    faces:exec==="OK"&&Array.isArray(verifiedFaces)&&verifiedFaces.length?"已核验定位："+verifiedFaces.length+" 个面":null,
  };
}

// 直接打开本机 G1 证据与从 Workbench 带 g1ref 深链核验通过，展示的是同一张共享证据卡。
// 两条入口只允许提示语不同，不允许信息层级/状态语义各写一套。
export function g1CardView({asset,report,evidence,verifiedFaces=null}){
  const exec=report?.checked??null;
  const ui=evidenceCardModel({asset,code:"SELF_INTERSECT",level:report?.level,exec,location:"verified"});
  const readout=g1CardReadout({detail:report?.msg,evidence,exec,verifiedFaces});
  const pens=exec==="OK"&&Array.isArray(evidence)?evidence.map(e=>e?.pen_mm).filter(Number.isFinite):[];
  const depth=pens.length?Math.max(...pens):null;
  return {
    ui,readout,depth,
    metrics:[readout.samples,readout.faces,depth==null?null:"样本最深真穿："+depth+" mm"],
  };
}

export function renderEvidenceCard(slot,model,action=null,summary="",metrics=[]){
  const add=(parent,tag,value,className)=>{
    const n=slot.ownerDocument.createElement(tag);
    n.textContent=value;n.className=className;parent.append(n);return n;
  };
  slot.replaceChildren();
  const body=add(slot,"div","","evidence-card-body");
  add(body,"h3",model.title,"evidence-card-title");
  const badges=add(body,"div","","evidence-card-badges");
  for(const field of model.fields)add(badges,"span",field.text,"evidence-card-badge").dataset.tone=field.tone;
  if(summary)add(body,"p",summary,"evidence-card-summary");
  const observed=metrics.filter(Boolean);
  if(observed.length){
    const counts=add(body,"ul","","evidence-card-counts");
    for(const metric of observed)add(counts,"li",metric,"");
  }
  if(action&&model.action){
    action.classList.add("evidence-card-action");
    slot.append(action);
  }
  slot.hidden=false;
}
