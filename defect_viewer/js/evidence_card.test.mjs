import test from "node:test";
import assert from "node:assert/strict";
import {evidenceCardModel, renderEvidenceCard, g1CardView} from "./evidence_semantics.mjs";

test("the same blocked report has independent execution and location states", () => {
  const report={code:"SELF_INTERSECT",level:"BLOCKED",exec:"OK",asset:"春琉常服 v1"};
  for (const [location, action] of [["handoff","在 Viewer 核对"],["verified","定位"]]) {
    const card=evidenceCardModel({...report,location});
    assert.equal(card.title,"春琉常服 v1 · 深穿");
    assert.deepEqual(card.fields.map(x=>x.text), [
      "报告分项：已阻断","报告检测：已执行",
      location==="handoff"?"本机定位：待核验":"本机定位：同版已核验",
    ]);
    assert.equal(card.action,action);
  }
  const skipped=evidenceCardModel({...report,exec:"SKIPPED",location:"verified"});
  assert.equal(skipped.action,null);
  assert.equal(skipped.fields[0].text,"报告分项：已阻断");
  assert.equal(evidenceCardModel({...report,location:"SAFE"}).action,null);
});

test("shared component inserts plain text and uses the caller's native action", () => {
  const node=(tag)=>({tag,ownerDocument:doc,children:[],dataset:{},classList:{add:()=>{}},
    append(...items){this.children.push(...items);},replaceChildren(...items){this.children=items;}});
  const doc={createElement:node};
  const root=node("div"), btn=node("button");
  renderEvidenceCard(root,evidenceCardModel({asset:"<b>春琉</b>",code:"SELF_INTERSECT",level:"BLOCKED",exec:"OK",location:"verified"}),btn);
  assert.equal(root.children[0].children[0].textContent,"<b>春琉</b> · 深穿");
  assert.equal(root.children.at(-1),btn);
  assert.equal(root.children[0].children[1].children[0].dataset.tone,"blocked");
});

test("deep report text, retained records and verified face IDs have separate sources", async () => {
  const {g1CardReadout}=await import("./evidence_semantics.mjs");
  const detail="深穿 4 处（真扎入 pen_depth ≥20mm，最深 20.8mm）；分档：不是摘要";
  const evidence=[[0,1],[2,1],[4,3],[5,6],[0,7]].map(([face_a,face_b])=>({face_a,face_b}));
  assert.deepEqual(g1CardReadout({detail,evidence,exec:"OK"}),{
    report:"报告读数：深穿 4 处（真扎入 pen_depth ≥20mm，最深 20.8mm）",
    samples:"报告保留样本：5 条",faces:null,
  });
  const faces=[0,1,2,3,4,5,6,7];
  const verified=g1CardReadout({detail,evidence,exec:"OK",verifiedFaces:faces});
  assert.equal(verified.faces,"已核验定位：8 个面");
  assert.equal(verified.samples,"报告保留样本：5 条");
});

test("partial and old report readouts do not manufacture zero or a complete count", async () => {
  const {g1CardReadout}=await import("./evidence_semantics.mjs");
  const detail="证据被截断；至少确认深穿 2 处；已见分档：省略";
  assert.equal(g1CardReadout({detail,exec:"OK"}).report,"报告读数：证据被截断；至少确认深穿 2 处");
  assert.deepEqual(g1CardReadout({evidence:[],exec:"OK"}),{report:null,samples:null,faces:null});
  assert.deepEqual(g1CardReadout({detail,exec:"UNVERIFIED",evidence:[{}],verifiedFaces:[0]}),{
    report:"报告读数：证据被截断；至少确认深穿 2 处",samples:null,faces:null,
  });
});

test("direct and handoff-verified G1 evidence share one card model and readout", () => {
  const report={level:"PASS_WITH_LIMITS",checked:"OK",msg:"深穿 1 处；分档：省略"};
  const evidence=[{face_a:0,face_b:1,pen_mm:12.4},{face_a:2,face_b:3,pen_mm:6.1},{face_a:4,face_b:5}];
  const faces=[0,1,2,3,4,5];
  for (const verifiedFaces of [null, faces]) {
    const view=g1CardView({asset:"丛雨",report,evidence,verifiedFaces});
    assert.deepEqual(view.ui, evidenceCardModel({asset:"丛雨",code:"SELF_INTERSECT",
      level:"PASS_WITH_LIMITS",exec:"OK",location:"verified"}));
    assert.equal(view.ui.action,"定位");
    assert.equal(view.readout.report,"报告读数：深穿 1 处");
    assert.equal(view.readout.samples,"报告保留样本：3 条");
    assert.deepEqual(view.metrics.filter(Boolean).at(-1),"样本最深真穿：12.4 mm");
  }
  const bad=g1CardView({asset:"丛雨",report:{level:"BLOCKED",checked:"UNVERIFIED",msg:"x"},
    evidence:[{pen_mm:12.4}],verifiedFaces:faces});
  assert.equal(bad.ui.fields[1].text,"报告检测：未验证");
  assert.deepEqual(bad.metrics.filter(Boolean),[]);
});
