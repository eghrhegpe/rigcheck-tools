import test from "node:test";
import assert from "node:assert/strict";
import {poseEvidenceModel, renderPoseEvidence} from "./pose_evidence.js";

const SHA = "a".repeat(64);
const sample = {
  schema: "pose_evidence_v1",
  asset: {id: "congyu", dir: "千恋万花-丛雨", label: "丛雨",
    version: {source_file: "source.blend", source_sha256: SHA, geo_hash: "geo123"}},
  formal: {verdict: "FAIL HAIR+CLOTH", worst: {hair: {p999: 25.4, part: "hair_01"}, cloth: null}},
  shadow: {enabled: true, mode: "risk", verdict_shadow: "FAIL HAIR+CLOTH",
    extra_poses: 12, new_class_fail: ["skin"], delta_p999: {skin: 0.5},
    observation_only: true, impact: "observation_only_never_changes_formal_verdict_or_exit_code"},
  localization: [{part: "other_03", class: "cloth", p999: 81.1, bone: "DEF-thigh.R", deg: 60, deg_z: -60, spike_rate: 0.07}],
  shadow_localization: [{part: "body", class: "skin", p999: 2.5, bone: "DEF-upper_arm.L", x: -60, z: 60}],
};
const opts = {assetId: "tripo_x", assetDir: "千恋万花-丛雨",
  versions: {blend: SHA, glb: "b".repeat(64)}};

const node = (tag) => ({tag, children: [], dataset: {}, className: "", textContent: "", type: "",
  attrs: {}, setAttribute(k, v) { this.attrs[k] = v; },
  append(...items) { this.children.push(...items); },
  replaceChildren(...items) { this.children = items; }});
const doc = {createElement: node};
const root = node("div"); root.ownerDocument = doc;

test("model keeps formal and shadow verdicts isolated and binds identity", () => {
  const m = poseEvidenceModel(sample, opts);
  assert.equal(m.ok, true);
  assert.equal(m.formal.verdict, "FAIL HAIR+CLOTH");
  assert.equal(m.shadow.verdict, "FAIL HAIR+CLOTH");
  assert.equal(m.shadow.observationOnly, true);
  assert.deepEqual(m.shadow.newClassFail, ["skin"]);
  assert.equal(m.identity.ok, true);
  assert.equal(m.localization[0].deg_z, -60);
  assert.equal(m.identity.sameAsset, true);
  assert.equal(m.identity.versionMatch, true);
  assert.equal(m.identity.kind, "blend");
  assert.match(m.identity.geoText, /几何指纹：geo123（当前未登记/);
  const bad = poseEvidenceModel({schema: "x"}, opts);
  assert.equal(bad.ok, false);
  assert.equal(bad.state, "missing");
  assert.match(bad.error, /未知（证据缺失/);
  const mismatch = poseEvidenceModel(sample, {...opts, assetDir: "别家角色",
    versions: {blend: "b".repeat(64), glb: "c".repeat(64)}});
  assert.equal(mismatch.identity.sameAsset, false);
  assert.equal(mismatch.identity.versionMatch, false);
  assert.equal(mismatch.identity.ok, false);
  const onlyGlb = poseEvidenceModel(sample, {...opts, versions: {blend: "", glb: SHA}});
  assert.equal(onlyGlb.identity.sameAsset, true);
  assert.equal(onlyGlb.identity.versionMatch, null);
  assert.match(onlyGlb.identity.versionText, /缺少同类型登记文件（blend）/);
  assert.equal(onlyGlb.identity.ok, false);
  const upper = poseEvidenceModel({...sample, asset: {...sample.asset, version: {...sample.asset.version, source_sha256: "A".repeat(64)}}}, opts);
  assert.equal(upper.identity.versionMatch, null);
  assert.match(upper.identity.versionText, /uppercase_not_allowed/);
  const kind = poseEvidenceModel({...sample, asset: {...sample.asset, version: {...sample.asset.version, source_kind: "glb", source_file: "scan.glb"}}}, opts);
  assert.equal(kind.identity.versionMatch, false);
  assert.equal(kind.identity.kind, "glb");
});

test("render has four regions, separate samples, and working locate callbacks", () => {
  const calls = [];
  const r = renderPoseEvidence(root, sample, {...opts, onLocate: (row, i) => calls.push([row, i])});
  assert.equal(r.ok, true);
  const card = root.children[0];
  assert.equal(card.dataset.testid, "vw-pose-evidence");
  const ids = card.children.map(c => c.dataset.testid).filter(Boolean);
  assert.deepEqual(ids, ["vw-pose-identity", "vw-pose-formal", "vw-pose-samples",
    "vw-pose-localization", "vw-pose-next"]);
  const formal = card.children[2];
  assert.equal(formal.children[1].textContent, "正式判词：FAIL HAIR+CLOTH");
  const shadow = formal.children[3];
  assert.equal(shadow.dataset.testid, "vw-pose-shadow");
  assert.match(shadow.children[2].textContent, /新增失败类别（仅观察）：skin/);
  assert.match(shadow.children[3].textContent, /不改正式判词或退出码/);
  const samples = card.children[3];
  assert.match(samples.children[1].textContent, /保留样本：未提供（未知）/);
  const loc = card.children[4];
  const btn = loc.children[1].children[0].children[0];
  assert.equal(btn.dataset.testid, "vw-pose-loc-btn");
  assert.match(btn.textContent, /查看候选姿态 · DEF-thigh.R 60°/);
  btn.onclick();
  assert.equal(calls.length, 1);
  assert.equal(calls[0][0].bone, "DEF-thigh.R");
  const next = card.children[5];
  assert.equal(next.dataset.testid, "vw-pose-next");
  assert.equal(next.tag, "button");
  assert.match(next.textContent, /下一步操作：查看候选姿态并复核最坏部位/);
  next.onclick();
  assert.equal(calls.length, 2);
  assert.equal(calls[1][1], 0);
});

test("shadow off does not invent failure; partial/missing stay explicit unknown", () => {
  const ev = {...sample, asset: {label: "<b>x</b>"}, shadow: {enabled: false}};
  renderPoseEvidence(root, ev, opts);
  const card = root.children[0];
  assert.equal(card.children[0].textContent, "<b>x</b> · 姿态证据");
  assert.equal(card.children[2].children[3].children[1].textContent, "影子模式未开启（默认关闭）");
  assert.equal(poseEvidenceModel(ev, opts).shadow.newClassFail.length, 0);
  const partial = poseEvidenceModel({schema: "pose_evidence_v1", formal: {verdict: "OK"}});
  assert.equal(partial.state, "partial");
  renderPoseEvidence(root, {schema: "pose_evidence_v1", formal: {verdict: "OK"}}, opts);
  assert.match(root.children[0].children.at(-1).textContent, /补跑定位证据/);
  const miss = poseEvidenceModel(null);
  assert.equal(miss.state, "missing");
  assert.match(miss.nextAction, /补录/);
  const present = poseEvidenceModel({...sample, samples: ["raw_01.png"]}, opts);
  assert.equal(present.samples.state, "present");
  assert.match(present.samples.text, /保留样本：1 份/);
});
