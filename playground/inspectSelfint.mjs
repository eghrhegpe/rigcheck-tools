function upperBound(arr, value) {
  let lo = 0,
    hi = arr.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (arr[mid] <= value) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}
function inside2d(
  px,
  py,
  pz,
  b0x,
  b0y,
  b0z,
  b1x,
  b1y,
  b1z,
  b2x,
  b2y,
  b2z,
  nx,
  ny,
  nz,
  margin,
) {
  const ax = Math.abs(nx),
    ay = Math.abs(ny),
    az = Math.abs(nz);
  let pa, pb, a0x, a0y, a1x, a1y, a2x, a2y;
  if (ax >= ay && ax >= az) {
    pa = py;
    pb = pz;
    a0x = b0y;
    a0y = b0z;
    a1x = b1y;
    a1y = b1z;
    a2x = b2y;
    a2y = b2z;
  } else if (ay >= az) {
    pa = px;
    pb = pz;
    a0x = b0x;
    a0y = b0z;
    a1x = b1x;
    a1y = b1z;
    a2x = b2x;
    a2y = b2z;
  } else {
    pa = px;
    pb = py;
    a0x = b0x;
    a0y = b0y;
    a1x = b1x;
    a1y = b1y;
    a2x = b2x;
    a2y = b2y;
  }
  const cr = (px2, py2, qx, qy, rx, ry) =>
    (px2 - rx) * (qy - ry) - (qx - rx) * (py2 - ry);
  const area = cr(a0x, a0y, a1x, a1y, a2x, a2y);
  if (Math.abs(area) <= 1e-18) return false;
  const sgn = area > 0 ? 1 : -1;
  const pts = [
    [a0x, a0y],
    [a1x, a1y],
    [a2x, a2y],
  ];
  let min = Infinity;
  for (let i = 0; i < 3; i++) {
    const q = pts[i],
      r = pts[(i + 1) % 3];
    const d = sgn * cr(pa, pb, q[0], q[1], r[0], r[1]);
    if (d <= 0) return false;
    if (d < min) min = d;
  }
  return min / Math.abs(area) >= margin;
}
function strictHit(coords, i, j, margin) {
  const bi = j * 9;
  const b0x = coords[bi],
    b0y = coords[bi + 1],
    b0z = coords[bi + 2];
  const b1x = coords[bi + 3],
    b1y = coords[bi + 4],
    b1z = coords[bi + 5];
  const b2x = coords[bi + 6],
    b2y = coords[bi + 7],
    b2z = coords[bi + 8];
  const e1x = b1x - b0x,
    e1y = b1y - b0y,
    e1z = b1z - b0z,
    e2x = b2x - b0x,
    e2y = b2y - b0y,
    e2z = b2z - b0z;
  const nx = e1y * e2z - e1z * e2y,
    ny = e1z * e2x - e1x * e2z,
    nz = e1x * e2y - e1y * e2x;
  const nn = Math.sqrt(nx * nx + ny * ny + nz * nz);
  if (!(nn > 1e-18)) return null;
  const ai = i * 9;
  for (let e = 0; e < 3; e++) {
    const o = e * 3,
      p = ((e + 1) % 3) * 3;
    const p0x = coords[ai + o],
      p0y = coords[ai + o + 1],
      p0z = coords[ai + o + 2];
    const q0x = coords[ai + p],
      q0y = coords[ai + p + 1],
      q0z = coords[ai + p + 2];
    const d0 = nx * (p0x - b0x) + ny * (p0y - b0y) + nz * (p0z - b0z);
    const d1 = nx * (q0x - b0x) + ny * (q0y - b0y) + nz * (q0z - b0z);
    if (d0 * d1 >= 0) continue;
    const t = d0 / (d0 - d1);
    if (!(t > 1e-7 && t < 1 - 1e-7)) continue;
    const px = p0x + t * (q0x - p0x),
      py = p0y + t * (q0y - p0y),
      pz = p0z + t * (q0z - p0z);
    if (
      !inside2d(
        px,
        py,
        pz,
        b0x,
        b0y,
        b0z,
        b1x,
        b1y,
        b1z,
        b2x,
        b2y,
        b2z,
        nx,
        ny,
        nz,
        margin,
      )
    )
      continue;
    return true;
  }
  return false;
}

// Strict edge crossings only. Coplanar overlap and boundary contact are excluded.
export function selfIntersectionStats(parts, opts = {}) {
  const maxTriangles = opts.maxTriangles ?? 120000,
    maxTotal = opts.maxCandidatePairs ?? 2000000,
    maxPer = opts.maxPairsPerTri ?? 4000,
    margin = opts.margin ?? 1e-4;
  let total = 0;
  for (const p of parts)
    total += p.indices
      ? p.indices.length / 3
      : Math.floor(p.position.length / 9);
  if (total > maxTriangles)
    return { skipped: true, triangles: total, reason: "triangles" };
  const coords = new Float64Array(total * 9),
    tris = new Uint32Array(total * 3),
    lo = new Float64Array(total * 3),
    hi = new Float64Array(total * 3);
  let t = 0;
  for (const part of parts) {
    const pos = part.position,
      idx = part.indices,
      m = part.matrix,
      base = part.base || 0;
    const n = pos.length / 3,
      count = idx ? idx.length / 3 : Math.floor(n / 3);
    const m0 = m ? m[0] : 1,
      m1 = m ? m[1] : 0,
      m2 = m ? m[2] : 0,
      m4 = m ? m[4] : 0,
      m5 = m ? m[5] : 1,
      m6 = m ? m[6] : 0,
      m8 = m ? m[8] : 0,
      m9 = m ? m[9] : 0,
      m10 = m ? m[10] : 1,
      m12 = m ? m[12] : 0,
      m13 = m ? m[13] : 0,
      m14 = m ? m[14] : 0;
    for (let k = 0; k < count; k++) {
      const ia = idx ? idx[k * 3] : k * 3,
        ib = idx ? idx[k * 3 + 1] : k * 3 + 1,
        ic = idx ? idx[k * 3 + 2] : k * 3 + 2;
      const ids = [ia, ib, ic],
        o = t * 9,
        vo = t * 3;
      let minx = Infinity,
        miny = Infinity,
        minz = Infinity,
        maxx = -Infinity,
        maxy = -Infinity,
        maxz = -Infinity;
      for (let r = 0; r < 3; r++) {
        const vi = ids[r],
          x = pos[vi * 3],
          y = pos[vi * 3 + 1],
          z = pos[vi * 3 + 2];
        const wx = m0 * x + m4 * y + m8 * z + m12,
          wy = m1 * x + m5 * y + m9 * z + m13,
          wz = m2 * x + m6 * y + m10 * z + m14;
        coords[o + r * 3] = wx;
        coords[o + r * 3 + 1] = wy;
        coords[o + r * 3 + 2] = wz;
        tris[vo + r] = base + vi;
        if (wx < minx) minx = wx;
        if (wx > maxx) maxx = wx;
        if (wy < miny) miny = wy;
        if (wy > maxy) maxy = wy;
        if (wz < minz) minz = wz;
        if (wz > maxz) maxz = wz;
      }
      lo[vo] = minx;
      lo[vo + 1] = miny;
      lo[vo + 2] = minz;
      hi[vo] = maxx;
      hi[vo + 1] = maxy;
      hi[vo + 2] = maxz;
      t++;
    }
  }
  const order = Array.from({ length: total }, (_, i) => i).sort(
    (a, b) => lo[a * 3] - lo[b * 3],
  );
  const sortedLo = Float64Array.from(order, (i) => lo[i * 3]);
  let candidates = 0,
    visits = 0,
    pairs = 0;

  // Two ordered vertex triples per crossing, bounded independently of the total.
  const samples = [];
  for (let ii = 0; ii < order.length; ii++) {
    const i = order[ii],
      end = upperBound(sortedLo, hi[i * 3]),
      i1 = i * 3;
    let cnt = 0;
    for (let kk = ii + 1; kk < end; kk++) {
      if (++visits > 80000000) return { skipped: true, reason: "sweep limit" };
      const j = order[kk],
        j1 = j * 3;
      if (
        lo[j1 + 1] > hi[i1 + 1] ||
        hi[j1 + 1] < lo[i1 + 1] ||
        lo[j1 + 2] > hi[i1 + 2] ||
        hi[j1 + 2] < lo[i1 + 2]
      )
        continue;
      if (++candidates > maxTotal || ++cnt > maxPer)
        return { skipped: true, reason: "candidate limit" };
      if (
        tris[i1] === tris[j1] ||
        tris[i1] === tris[j1 + 1] ||
        tris[i1] === tris[j1 + 2] ||
        tris[i1 + 1] === tris[j1] ||
        tris[i1 + 1] === tris[j1 + 1] ||
        tris[i1 + 1] === tris[j1 + 2] ||
        tris[i1 + 2] === tris[j1] ||
        tris[i1 + 2] === tris[j1 + 1] ||
        tris[i1 + 2] === tris[j1 + 2]
      )
        continue;
      if (strictHit(coords, i, j, margin) || strictHit(coords, j, i, margin)) {
        pairs++;
        if (samples.length < 256)
          samples.push([...tris.subarray(i1, i1 + 3), ...tris.subarray(j1, j1 + 3)]);
      }
    }
  }
  return { triangles: total, candidates, pairs, samples };
}
