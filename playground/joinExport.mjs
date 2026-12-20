// Serialize an OBJ triangle model with accepted join UV edits applied.
// Every corner gets its own vt entry so seams can be welded without disturbing
// unrelated faces that used to share a vt index.
const num = value => {
  const rounded = Number(value.toPrecision(9));
  return Object.is(rounded, -0) || rounded === 0 ? '0' : String(rounded);
};

export function exportObjText(model, edits = null) {
  const part = model.parts?.[0];
  const layer = part?.uvLayer;
  if (!part || !layer) throw Error('no-uv');
  const position = part.position;
  const faceById = model.uvScales?.faceById ?? [];
  const lines = ['# rigcheck-tools join apply export'];
  for (let i = 0; i < position.length; i += 3)
    lines.push(`v ${num(position[i])} ${num(position[i + 1])} ${num(position[i + 2])}`);
  const faceLines = [];
  let vt = 0;
  let count = 0;
  for (let t = 0; t * 3 < layer.indices.length; t++) {
    const ids = [layer.indices[t * 3], layer.indices[t * 3 + 1], layer.indices[t * 3 + 2]];
    const faceId = layer.faceIds?.[t] ?? t;
    const face = faceById[faceId];
    if (!face) throw Error('format');
    const verts = face.verts.map(index => index - (part.base ?? 0) + 1);
    if (ids.some(id => id < 0)) {
      faceLines.push(`f ${verts.join(' ')}`);
      count++;
      continue;
    }
    const uv = edits?.get(face) ?? face.uv;
    if (!uv) throw Error('no-uv');
    const refs = [];
    for (let k = 0; k < 3; k++) {
      vt++;
      lines.push(`vt ${num(uv[k * 2])} ${num(uv[k * 2 + 1])}`);
      refs.push(`${verts[k]}/${vt}`);
    }
    faceLines.push(`f ${refs.join(' ')}`);
    count++;
  }
  return {text: [...lines, ...faceLines].join('\n') + '\n', faces: count, vt};
}
