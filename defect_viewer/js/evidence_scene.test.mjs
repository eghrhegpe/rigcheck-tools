import test from "node:test";
import assert from "node:assert/strict";
import {validateMeshTarget, localizationStates, verifySameReport} from "./evidence_scene.js";

const defect = {
  mesh_scope_source_hash: "scope-1",
  meshes: [{name: "body", offset: 0, count: 4}, {name: "cloth", offset: 4, count: 3}],
  positions: new Array(21).fill(0),
  triangles: [0, 1, 2, 0, 2, 3, 4, 5, 6, 4, 0, 1],
};
const target = {
  schema: "pose_localization_v1", mesh_id: "cloth", mesh_part: "clothing",
  mesh_source_hash: "scope-1", space: "gltf_yup_world",
  vertex_offset: 4, vertex_count: 3, vertex_ids: [4, 5, 6],
  face_ids: [2], bone: "DEF-thigh.R", pose_deg: 60, class: "cloth",
};

test("mesh target validates exact only with matching scope hash", () => {
  const ok = validateMeshTarget(target, defect);
  assert.equal(ok.state, "exact");
  assert.deepEqual(ok.faceIds, [2]);
  assert.equal(validateMeshTarget(null, defect).reason, "target_missing");
  assert.equal(validateMeshTarget({...target, schema: "x"}, defect).reason, "target_schema_mismatch");
  assert.equal(validateMeshTarget({...target, mesh_id: "hair"}, defect).reason, "target_mesh_not_in_defect");
  assert.equal(validateMeshTarget({...target, vertex_offset: 0}, defect).reason, "target_mesh_range_mismatch");
  assert.equal(validateMeshTarget({...target, vertex_ids: [0, 5]}, defect).reason, "target_vertex_out_of_mesh_range");
  assert.equal(validateMeshTarget({...target, face_ids: [3]}, defect).reason, "target_face_outside_mesh");
  assert.equal(validateMeshTarget({...target, face_ids: [99]}, defect).reason, "target_face_out_of_defect_bounds");
  assert.equal(validateMeshTarget({...target, mesh_source_hash: "other"}, defect).reason,
    "target_mesh_source_hash_mismatch");
  const noHash = {...defect}; delete noHash.mesh_scope_source_hash;
  assert.equal(validateMeshTarget(target, noHash).state, "candidate");
  assert.equal(validateMeshTarget(target, noHash).reason, "mesh_scope_hash_unavailable");
});

test("per-mesh digest and scope digest are verified separately", () => {
  const d2 = {...defect, mesh_source_hashes: {body: "mesh-body", cloth: "mesh-cloth"}};
  const t2 = {...target, mesh_source_hash: "mesh-cloth", mesh_scope_source_hash: "scope-1"};
  const ok = validateMeshTarget(t2, d2);
  assert.equal(ok.state, "exact");
  assert.equal(validateMeshTarget({...t2, mesh_source_hash: "scope-1"}, d2).reason,
    "target_mesh_source_hash_mismatch");
  assert.equal(validateMeshTarget({...t2, mesh_scope_source_hash: "scope-other"}, d2).reason,
    "target_mesh_scope_source_hash_mismatch");
  assert.equal(validateMeshTarget({...t2, mesh_scope_source_hash: ""}, d2).reason,
    "target_mesh_scope_hash_missing");
  assert.equal(validateMeshTarget(t2, {...d2, mesh_scope_source_hash: "scope-other"}).reason,
    "target_mesh_scope_source_hash_mismatch");
  assert.equal(validateMeshTarget({...t2, mesh_id: "body", vertex_offset: 0, vertex_count: 4,
    vertex_ids: [0, 1, 2], face_ids: [0]}, d2).reason, "target_mesh_source_hash_mismatch");
});

test("face order digest protects triangle index identity", () => {
  const d3 = {...defect, mesh_source_hashes: {cloth: "mesh-cloth"},
    mesh_face_order_hashes: {cloth: "tri-order-1"}};
  const t3 = {...target, mesh_source_hash: "mesh-cloth", mesh_scope_source_hash: "scope-1",
    face_order_hash: "tri-order-1"};
  assert.equal(validateMeshTarget(t3, d3).state, "exact");
  assert.equal(validateMeshTarget({...t3, face_order_hash: "tri-order-2"}, d3).reason,
    "face_order_mismatch");
  assert.equal(validateMeshTarget({...t3, face_order_hash: ""}, d3).reason,
    "face_order_hash_missing");
  assert.equal(validateMeshTarget(t3, d3).state, "exact");
  const noOrder = {...t3, mesh_face_order_hashes: {}}; delete noOrder.face_order_hash;
  assert.equal(validateMeshTarget(noOrder, d3).reason, "face_order_hash_missing");
  const oldDefect = {...defect, mesh_source_hashes: {cloth: "mesh-cloth"}};
  assert.equal(validateMeshTarget(t3, oldDefect).reason, "face_order_hash_unavailable");
  const legacyTarget = {...t3}; delete legacyTarget.face_order_hash;
  assert.equal(validateMeshTarget(legacyTarget, oldDefect).state, "exact");
});

test("bone, mesh and overall states stay separate", () => {
  const exactMesh = {state: "exact", reason: "", meshId: "cloth", faceIds: [2], vertexIds: [4, 5, 6]};
  const s = localizationStates({candidateFound: true, focusState: "exact", meshCheck: exactMesh,
    identity: {sameAsset: true, versionMatch: true}, sameReportVerified: false});
  assert.equal(s.bone, "exact");
  assert.equal(s.mesh, "exact");
  assert.equal(s.overall, "CANDIDATE");
  assert.ok(s.reasons.includes("report_not_verified_same_version"));
  const ex = localizationStates({candidateFound: true, focusState: "exact", meshCheck: exactMesh,
    identity: {sameAsset: true, versionMatch: true}, sameReportVerified: true});
  assert.equal(ex.overall, "EXACT");
  const fallback = localizationStates({candidateFound: true, focusState: "fallback",
    meshCheck: {state: "unavailable", reason: "target_missing"},
    identity: {sameAsset: true, versionMatch: true}});
  assert.equal(fallback.overall, "CANDIDATE");
  assert.equal(fallback.bone, "fallback");
  assert.equal(fallback.mesh, "unavailable");
  const none = localizationStates({candidateFound: false});
  assert.equal(none.overall, "UNAVAILABLE");
  assert.equal(none.bone, "unavailable");
  assert.equal(none.mesh, "unavailable");
});

const reportEvidence = {
  asset: {version: {source_file: "hero.blend", source_sha256: "a".repeat(64), source_kind: "blend"}},
};
const reportRow = {target: {
  schema: "pose_localization_v1", space: "gltf_yup_world",
  mesh_id: "cloth", mesh_source_hash: "mesh-cloth", mesh_scope_source_hash: "scope-1",
  face_order_hash: "tri-order-1",
}};
const reportDefect = {
  src_sha256: "a".repeat(64), source: "rigcheck-dist/角色/hero.blend",
  space: "gltf_yup_world", mesh_scope_source_hash: "scope-1",
  mesh_source_hashes: {cloth: "mesh-cloth"},
  mesh_face_order_hashes: {cloth: "tri-order-1"},
};

test("same report verifies strict source SHA prefix, filename and topology bindings", () => {
  const ok = verifySameReport({evidence: reportEvidence, row: reportRow, defect: reportDefect});
  assert.equal(ok.verified, true);
  assert.deepEqual(ok.reasons, []);
  const badSha = verifySameReport({evidence: reportEvidence, row: reportRow,
    defect: {...reportDefect, src_sha256: "b".repeat(64)}});
  assert.equal(badSha.verified, false);
  assert.ok(badSha.reasons.includes("report_source_sha_mismatch"));
  const legacyShort = verifySameReport({evidence: reportEvidence, row: reportRow,
    defect: {...reportDefect, src_sha256: "a".repeat(16)}});
  assert.equal(legacyShort.verified, false);
  assert.ok(legacyShort.reasons.includes("defect_source_sha_not_full"));
  const badFile = verifySameReport({evidence: reportEvidence, row: reportRow,
    defect: {...reportDefect, source: "rigcheck-dist/角色/other.blend"}});
  assert.ok(badFile.reasons.includes("report_source_file_mismatch"));
  const badScope = verifySameReport({evidence: reportEvidence, row: reportRow,
    defect: {...reportDefect, mesh_scope_source_hash: "scope-2"}});
  assert.ok(badScope.reasons.includes("report_mesh_scope_mismatch"));
  const badMesh = verifySameReport({evidence: reportEvidence, row: reportRow,
    defect: {...reportDefect, mesh_source_hashes: {cloth: "mesh-other"}}});
  assert.ok(badMesh.reasons.includes("report_mesh_source_hash_mismatch"));
  const badOrder = verifySameReport({evidence: reportEvidence, row: reportRow,
    defect: {...reportDefect, mesh_face_order_hashes: {cloth: "tri-order-2"}}});
  assert.ok(badOrder.reasons.includes("report_face_order_mismatch"));
  const badSpace = verifySameReport({evidence: reportEvidence, row: reportRow,
    defect: {...reportDefect, space: "blender_zup"}});
  assert.ok(badSpace.reasons.includes("report_space_mismatch"));
  const legacyTarget = {target: {...reportRow.target}};
  delete legacyTarget.target.face_order_hash;
  const badTarget = verifySameReport({evidence: reportEvidence, row: legacyTarget, defect: reportDefect});
  assert.ok(badTarget.reasons.includes("target_face_order_hash_missing"));
  const missingDefect = verifySameReport({evidence: reportEvidence, row: reportRow, defect: {}});
  assert.equal(missingDefect.verified, false);
  assert.ok(missingDefect.reasons.includes("defect_source_sha_missing"));
  assert.ok(missingDefect.reasons.includes("defect_mesh_scope_hash_missing"));
});
