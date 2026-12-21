/* 姿态证据 → 3D 场景的可核验状态：网格级 target 校验 + 骨骼/网格/总状态分离。 */
const SCHEMA = "pose_localization_v1";
const SPACE = "gltf_yup_world";

const isInt = x => Number.isInteger(x);
const arrInt = v => Array.isArray(v) && v.every(x => isInt(x) && x >= 0)
  && new Set(v).size === v.length;

export function validateMeshTarget(target, defect = {}) {
  const unavailable = reason => ({state: "unavailable", reason});
  if (!target || typeof target !== "object") return unavailable("target_missing");
  if (target.schema !== SCHEMA) return unavailable("target_schema_mismatch");
  if (target.space !== SPACE) return unavailable("target_space_mismatch");
  if (typeof target.mesh_id !== "string" || !target.mesh_id) return unavailable("target_mesh_id_missing");
  if (!isInt(target.vertex_offset) || target.vertex_offset < 0) return unavailable("target_vertex_offset_invalid");
  if (!isInt(target.vertex_count) || target.vertex_count <= 0) return unavailable("target_vertex_count_invalid");
  if (!arrInt(target.vertex_ids) || !target.vertex_ids.length) return unavailable("target_vertex_ids_invalid");
  if (!arrInt(target.face_ids)) return unavailable("target_face_ids_invalid");
  if (typeof target.mesh_source_hash !== "string" || !target.mesh_source_hash) {
    return unavailable("target_mesh_source_hash_missing");
  }
  const meshes = Array.isArray(defect.meshes) ? defect.meshes : [];
  const m = meshes.find(x => x && x.name === target.mesh_id);
  if (!m) return unavailable("target_mesh_not_in_defect");
  if (m.offset !== target.vertex_offset || m.count !== target.vertex_count) {
    return unavailable("target_mesh_range_mismatch");
  }
  const lo = m.offset, hi = m.offset + m.count;
  if (target.vertex_ids.some(v => v < lo || v >= hi)) return unavailable("target_vertex_out_of_mesh_range");
  const positions = Array.isArray(defect.positions) ? defect.positions : null;
  if (positions && positions.length) {
    const nPos = positions.length === defect.n_verts ? positions.length : Math.floor(positions.length / 3);
    if (target.vertex_ids.some(v => v >= nPos)) return unavailable("target_vertex_out_of_defect_bounds");
  }
  const rawTris = Array.isArray(defect.triangles) ? defect.triangles : [];
  const tris = Array.isArray(rawTris[0]) ? rawTris.flat() : rawTris;
  const nTri = Math.floor(tris.length / 3);
  if (target.face_ids.some(f => f >= nTri)) return unavailable("target_face_out_of_defect_bounds");
  for (const f of target.face_ids) {
    const a = tris[f * 3], b = tris[f * 3 + 1], c = tris[f * 3 + 2];
    if (![a, b, c].every(v => isInt(v) && v >= lo && v < hi)) {
      return unavailable("target_face_outside_mesh");
    }
  }
  if (target.face_ids.length) {
    const fv = new Set();
    for (const f of target.face_ids) {
      fv.add(tris[f * 3]); fv.add(tris[f * 3 + 1]); fv.add(tris[f * 3 + 2]);
    }
    if (!target.vertex_ids.some(v => fv.has(v))) return unavailable("target_vertex_ids_do_not_touch_faces");
  }
  const scopeHash = defect.mesh_scope_source_hash || defect.mesh_scope?.source_hash || "";
  const perHashes = defect.mesh_source_hashes && typeof defect.mesh_source_hashes === "object"
    ? defect.mesh_source_hashes : null;
  const meshHash = perHashes ? perHashes[target.mesh_id] : "";
  if (typeof meshHash === "string" && meshHash) {
    if (target.mesh_source_hash !== meshHash) return unavailable("target_mesh_source_hash_mismatch");
    if (typeof target.mesh_scope_source_hash !== "string" || !target.mesh_scope_source_hash) {
      return {state: "candidate", reason: "target_mesh_scope_hash_missing",
        meshId: target.mesh_id, vertexIds: target.vertex_ids, faceIds: target.face_ids};
    }
    if (!scopeHash) {
      return {state: "candidate", reason: "mesh_scope_hash_unavailable",
        meshId: target.mesh_id, vertexIds: target.vertex_ids, faceIds: target.face_ids};
    }
    if (target.mesh_scope_source_hash !== scopeHash) {
      return unavailable("target_mesh_scope_source_hash_mismatch");
    }
    const faceHashes = defect.mesh_face_order_hashes && typeof defect.mesh_face_order_hashes === "object"
      ? defect.mesh_face_order_hashes : null;
    if (faceHashes) {
      const fh = faceHashes[target.mesh_id];
      if (typeof fh !== "string" || !fh) return unavailable("face_order_hash_unavailable");
      if (typeof target.face_order_hash !== "string" || !target.face_order_hash) {
        return unavailable("face_order_hash_missing");
      }
      if (target.face_order_hash !== fh) return unavailable("face_order_mismatch");
    } else if (target.face_order_hash) {
      return unavailable("face_order_hash_unavailable");
    }
    return {state: "exact", reason: "",
      meshId: target.mesh_id, vertexIds: target.vertex_ids, faceIds: target.face_ids};
  }
  if (!scopeHash) {
    return {state: "candidate", reason: "mesh_scope_hash_unavailable",
      meshId: target.mesh_id, vertexIds: target.vertex_ids, faceIds: target.face_ids};
  }
  if (target.mesh_source_hash !== scopeHash) return unavailable("target_mesh_source_hash_mismatch");
  return {state: "exact", reason: "",
    meshId: target.mesh_id, vertexIds: target.vertex_ids, faceIds: target.face_ids};
}

export function verifySameReport(arg) {
  const {evidence, row, defect} = arg || {};
  const reasons = [];
  const ver = (evidence && evidence.asset && evidence.asset.version) || {};
  const evSha = String(ver.source_sha256 || "").toLowerCase();
  const evFile = String(ver.source_file || "");
  const defSha = String((defect && defect.src_sha256) || "").toLowerCase();
  const defSource = String((defect && defect.source) || "");
  const target = (row && row.target) || {};
  if (!/^[0-9a-f]{64}$/.test(evSha)) reasons.push("evidence_source_sha_missing");
  const defShaValid = /^[0-9a-f]{64}$/.test(defSha);
  if (!defSha) reasons.push("defect_source_sha_missing");
  else if (!defShaValid) reasons.push("defect_source_sha_not_full");
  if (evSha && defShaValid && evSha !== defSha) reasons.push("report_source_sha_mismatch");
  if (!evFile) reasons.push("evidence_source_file_missing");
  const defBase = defSource.split(/[\\/]/).pop();
  if (!defBase) reasons.push("defect_source_missing");
  else if (evFile && defBase !== evFile) reasons.push("report_source_file_mismatch");
  if (!defect || defect.space !== target.space || !target.space) reasons.push("report_space_mismatch");
  if (typeof target.mesh_scope_source_hash !== "string" || !target.mesh_scope_source_hash) {
    reasons.push("target_mesh_scope_hash_missing");
  }
  if (!defect || typeof defect.mesh_scope_source_hash !== "string" || !defect.mesh_scope_source_hash) {
    reasons.push("defect_mesh_scope_hash_missing");
  } else if (target.mesh_scope_source_hash && target.mesh_scope_source_hash !== defect.mesh_scope_source_hash) {
    reasons.push("report_mesh_scope_mismatch");
  }
  if (typeof target.mesh_id !== "string" || !target.mesh_id) reasons.push("target_mesh_id_missing");
  if (typeof target.mesh_source_hash !== "string" || !target.mesh_source_hash) {
    reasons.push("target_mesh_source_hash_missing");
  }
  const per = (defect && defect.mesh_source_hashes) || {};
  if (target.mesh_id && target.mesh_source_hash && per[target.mesh_id] !== target.mesh_source_hash) {
    reasons.push("report_mesh_source_hash_mismatch");
  }
  if (typeof target.face_order_hash !== "string" || !target.face_order_hash) {
    reasons.push("target_face_order_hash_missing");
  } else {
    const fh = (defect && defect.mesh_face_order_hashes && defect.mesh_face_order_hashes[target.mesh_id]) || "";
    if (!fh || fh !== target.face_order_hash) reasons.push("report_face_order_mismatch");
  }
  return {
    verified: reasons.length === 0,
    reasons,
    binding: "defect_src_sha256_full_equals_evidence_source_sha256+mesh_scope+mesh_source+face_order+source_file+space",
    evidence_source_sha256: evSha,
    defect_src_sha256: defSha,
  };
}

export function localizationStates(arg) {
  const {candidateFound, focusState, meshCheck, identity, sameReportVerified} = arg || {};
  const bone = focusState === "exact" || focusState === "fallback" || focusState === "unavailable"
    ? focusState : "unavailable";
  const mesh = meshCheck && ["exact", "candidate", "unavailable"].includes(meshCheck.state)
    ? meshCheck.state : "unavailable";
  const reasons = [];
  if (meshCheck && meshCheck.reason) reasons.push(meshCheck.reason);
  if (!candidateFound) {
    return {overall: "UNAVAILABLE", bone, mesh, reasons: reasons.length ? reasons : ["candidate_not_found"]};
  }
  const identityExact = identity && identity.sameAsset === true && identity.versionMatch === true;
  const exact = sameReportVerified === true && identityExact && bone === "exact" && mesh === "exact";
  if (!exact) {
    if (sameReportVerified !== true) reasons.push("report_not_verified_same_version");
    if (!identityExact) reasons.push("asset_identity_not_exact");
    if (bone !== "exact") reasons.push("bone_" + bone);
    if (mesh !== "exact") reasons.push("mesh_" + mesh);
  }
  return {overall: exact ? "EXACT" : "CANDIDATE", bone, mesh, reasons};
}
