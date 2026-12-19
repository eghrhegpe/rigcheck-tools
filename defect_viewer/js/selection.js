// IDs are local to one geometry and one index space. Never infer correspondence from counts.
export function selectionKey(finding, space, ids) {
  return JSON.stringify([finding.code, finding.msg, space, ids]);
}

export function validId(id, size) {
  return Number.isSafeInteger(id) && id >= 0 && id < size;
}

// Convert a shell -> vertex or island -> triangle membership table, never between the two.
export function members(map, size, count, id) {
  if (!map || map.length !== size || !validId(id, count)) return null;
  const result = [];
  for (let i = 0; i < size; i++) if (map[i] === id) result.push(i);
  return result.length ? result : null;
}

// Spans come from the same GLB parser as the findings. No partial pins on invalid input.
export function locateVertices(ids, spans, size) {
  if (!Array.isArray(ids)) return null;
  let end = 0;
  for (const {base, count} of spans) {
    if (base !== end || !Number.isSafeInteger(count) || count <= 0) return null;
    end += count;
  }
  if (end !== size) return null;
  const result = [];
  for (const id of ids) {
    if (!validId(id, size)) return null;
    let lo = 0, hi = spans.length;
    while (lo + 1 < hi) {
      const mid = Math.floor((lo + hi) / 2);
      if (spans[mid].base <= id) lo = mid;
      else hi = mid;
    }
    result.push([lo, id - spans[lo].base]);
  }
  return result;
}

// Same-file indices must agree exactly. Other versions need a server-verified bijection.
export function matchUvFaces(source, mesh, triIsland, count, proof) {
  const reject = reason => ({ok:false, reason});
  if (!mesh || mesh.error || !triIsland) return reject('没有可读的 UV 几何');
  if (mesh.truncated !== false) return reject('UV 网格不完整');
  const cross = source?.sha !== mesh.src_sha;
  const match = proof?.uv_match;
  if (!/^[a-f0-9]{16}$/i.test(source?.sha ?? '') || !/^[a-f0-9]{16}$/i.test(mesh.src_sha ?? ''))
    return reject('缺少来源校验');
  if (cross && (proof?.face_mapping_safe !== true || proof.verdict !== 'SAFE' ||
      proof.src_sha !== source.sha || proof.dir !== source.dir || proof.obj !== source.obj ||
      match?.target_sha !== mesh.src_sha || proof.face_count !== mesh.triangles))
    return reject('源文件不同或缺少来源校验');
  const indices = mesh.indices;
  if (!indices?.length || indices.length !== source.indices?.length ||
      indices.length !== triIsland.length * 3 || (!cross && mesh.vertices !== source.vertices) ||
      mesh.triangles !== triIsland.length) return reject('网格规模不一致');
  for (let i = 0; i < indices.length; i++) {
    if (!validId(indices[i], mesh.vertices) || (!cross && indices[i] !== source.indices[i]))
      return reject('三角形索引或顺序不一致');
  }
  if (!source.faces?.length) return reject('没有选中面');
  const islands = new Set();
  for (const id of source.faces) {
    if (!validId(id, triIsland.length)) return reject('源面号越界');
    const face = cross ? match.mapping?.[id] : id;
    if (!validId(face, triIsland.length) || !validId(triIsland[face], count))
      return reject('面号或 UV 岛号越界');
    islands.add(triIsland[face]);
  }
  return {ok:true, islands:[...islands]};
}
