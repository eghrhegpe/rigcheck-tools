import test from "node:test";
import assert from "node:assert/strict";
import {poseEvidenceModel, renderPoseEvidence} from "./pose_evidence.js";

const sample = {
  schema: "pose_evidence_v1", asset: {id: "congyu", label: "丛雨"},
  formal: {verdict: "FAIL HAIR+CLOTH", worst: {hair: {p999: 25.4, part: "hair_01"}, cloth: null}},
  shadow: {enabled: true, mode: "risk", verdict_shadow: "FAIL HAIR+CLOTH",
    extra_poses: 12, new_class_fail: ["skin"], delta_p999: {skin: 0.5},
    observation_only: true, impact: "observation_only_never_changes_formal_verdict_or_exit_code"},
  localization: [{part: "other_03", class: "cloth", p999: 81.1, bone: "DEF-thigh.R", deg: 60, spike_rate: 0.07}],
  shadow_localization: [{part: "body", class: "skin", p999: 2.5, bone: "DEF-upper_arm.L", x: -60, z: 60}],
};

const node = (tag) => ({tag, children: [], dataset: {}, className: "", textContent: "",
  attrs: {}, setAttribute(k, v) { this.attrs[k] = v; },
  append(...items) { this.children.push(...items); },
  replaceChildren(...items) { this.children = items; }});
const doc = {createElement: node};
const root = node("div"); root.ownerDocument = doc;

test("model keeps formal and shadow verdicts isolated", () => {
  const m = poseEvidenceModel(sample);
  assert.equal(m.ok, true);
  assert.equal(m.formal.verdict, "FAIL HAIR+CLOTH");
  assert.equal(m.shadow.verdict, "FAIL HAIR+CLOTH");
  assert.equal(m.shadow.observationOnly, true);
  assert.deepEqual(m.shadow.newClassFail, ["skin"]);
  const bad = poseEvidenceModel({schema: "x"});
  assert.equal(bad.ok, false);
  assert.equal(bad.state, "missing");
  assert.match(bad.error, /未知（证据缺失/);
});

test("render separates three layers and labels shadow as observation only", () => {
  const r = renderPoseEvidence(root, sample);
  assert.equal(r.ok, true);
  const card = root.children[0];
  assert.equal(card.dataset.testid, "vw-pose-evidence");
  assert.equal(card.attrs.role, "region");
  const ids = card.children.map(c => c.dataset.testid).filter(Boolean);
  assert.deepEqual(ids, ["vw-pose-formal", "vw-pose-shadow", "vw-pose-localization", "vw-pose-next"]);
  const formal = card.children[1];
  assert.equal(formal.children[1].textContent, "正式判词：FAIL HAIR+CLOTH");
  const shadow = card.children[2];
  assert.match(shadow.children[2].textContent, /新增失败类别（仅观察）：skin/);
  assert.match(shadow.children[3].textContent, /不改正式判词或退出码/);
  assert.equal(card.children.at(-1).dataset.testid, "vw-pose-next");
  assert.match(card.children.at(-1).textContent, /下一步：查看定位证据/);
  assert.match(card.children[3].children.find(c => c.className === "pose-evidence-note").textContent, /保留样本：未提供/);
});

test("shadow off does not invent failure and unsafe text stays plain", () => {
  const ev = {...sample, asset: {label: "<b>x</b>"}, shadow: {enabled: false}};
  renderPoseEvidence(root, ev);
  const card = root.children[0];
  assert.equal(card.children[0].textContent, "<b>x</b> · 姿态证据");
  assert.equal(card.children[2].children[1].textContent, "影子模式未开启（默认关闭）");
  assert.equal(poseEvidenceModel(ev).shadow.newClassFail.length, 0);
  const partial = poseEvidenceModel({schema: "pose_evidence_v1", formal: {verdict: "OK"}});
  assert.equal(partial.state, "partial");
  renderPoseEvidence(root, {schema: "pose_evidence_v1", formal: {verdict: "OK"}});
  assert.match(root.children[0].children.at(-1).textContent, /下一步：抽查定位读数/);
  const miss = poseEvidenceModel(null);
  assert.equal(miss.state, "missing");
  assert.match(miss.nextAction, /补录/);
});
