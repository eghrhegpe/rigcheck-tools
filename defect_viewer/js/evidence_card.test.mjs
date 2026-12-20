import test from "node:test";
import assert from "node:assert/strict";
import {evidenceCardModel, renderEvidenceCard} from "./evidence_semantics.mjs";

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
