// 纯计算：拓扑统计与 UV 结构分析，供 GLB/VRM 与 OBJ 共用。
// UV 重叠口径移植自 tools/uv/uv_overlap.py：同材质、AABB sweep-line、SAT 预筛、
// 半平面裁剪真实面积、尘埃阈 1e-6；岛键与世界位置+UV 量化到 1e-5（同 glb_uv_peek）。

export const TRI_AREA_MIN = 1e-12;
export const UV_DEGENERATE_AREA = 1e-12;
export const UV_DUST = 1e-6;
export const UV_DEGENERATE_WARN = 0.001;
export const MAX_UV_OVERLAP = 60000;
export const VERT_WARN = 200000;
export const INFLUENCE_WARN = 4;
export const JOINT_PALETTE_WARN = 256;
export const UV_NEEDLE_ASPECT = 1000;
export const UV_DISTORT_RATIO = 3;
export const UV_CANVAS_EPS = 1e-6;
export const UV_BLUR_PX_PER_M = 500;
export const UV_AMPLE_PX_PER_M = 2000;
export const UV_OVER_PX_PER_M = UV_AMPLE_PX_PER_M * 5;
export const UV_MAJOR_ISLAND_AREA_PCT = 0.5;
export const UV_SPREAD_X_WARN = 3;
const EDGE_TOL = 1e-9;
const SAT_TOL = 1e-7;
const WELD = 1e4;              // 0.1mm 网格量化，对齐 core/mesh_io.py WELD_TOL_DIGITS=4
const EDGE_BASE = 16777216;    // 焊接顶点序号 < 2^24，边键 lo*BASE+hi 在安全整数内

export function topologyStats(parts) {
  let triangles = 0, degenerate = 0, boundaryEdges = 0, nonmanifoldEdges = 0;
  const degenerateVerts = [], nonmanifoldVerts = [];
  const weldMap = new Map(), repOrig = [];
  const edges = new Map();
  const addVert = (list, id) => {
    if (list.length < 64 && !list.includes(id)) list.push(id);
  };
  for (const part of parts) {
    const {position, indices, base = 0, matrix} = part;
    const n = position.length / 3;
    const remap = new Int32Array(n);
    const m0 = matrix ? matrix[0] : 1, m1 = matrix ? matrix[1] : 0, m2 = matrix ? matrix[2] : 0;
    const m4 = matrix ? matrix[4] : 0, m5 = matrix ? matrix[5] : 1, m6 = matrix ? matrix[6] : 0;
    const m8 = matrix ? matrix[8] : 0, m9 = matrix ? matrix[9] : 0, m10 = matrix ? matrix[10] : 1;
    const m12 = matrix ? matrix[12] : 0, m13 = matrix ? matrix[13] : 0, m14 = matrix ? matrix[14] : 0;
    for (let i = 0; i < n; i++) {
      const x = position[i * 3], y = position[i * 3 + 1], z = position[i * 3 + 2];
      const wx = m0 * x + m4 * y + m8 * z + m12;
      const wy = m1 * x + m5 * y + m9 * z + m13;
      const wz = m2 * x + m6 * y + m10 * z + m14;
      const key = Math.round(wx * WELD) + ',' + Math.round(wy * WELD) + ',' + Math.round(wz * WELD);
      let rep = weldMap.get(key);
      if (rep === undefined) {
        rep = repOrig.length;
        weldMap.set(key, rep);
        repOrig.push(base + i);
      }
      remap[i] = rep;
    }
    const count = indices ? indices.length / 3 : Math.floor(n / 3);
    for (let t = 0; t < count; t++) {
      const a = indices ? indices[t * 3] : t * 3;
      const b = indices ? indices[t * 3 + 1] : t * 3 + 1;
      const c = indices ? indices[t * 3 + 2] : t * 3 + 2;
      triangles++;
      const wa = remap[a], wb = remap[b], wc = remap[c];
      if (wa === wb || wb === wc || wa === wc) {
        degenerate++;
        addVert(degenerateVerts, base + a);
        addVert(degenerateVerts, base + b);
        addVert(degenerateVerts, base + c);
        continue;
      }
      const ax = position[a * 3], ay = position[a * 3 + 1], az = position[a * 3 + 2];
      const e1x = position[b * 3] - ax, e1y = position[b * 3 + 1] - ay, e1z = position[b * 3 + 2] - az;
      const e2x = position[c * 3] - ax, e2y = position[c * 3 + 1] - ay, e2z = position[c * 3 + 2] - az;
      const nx = e1y * e2z - e1z * e2y;
      const ny = e1z * e2x - e1x * e2z;
      const nz = e1x * e2y - e1y * e2x;
      if (!(Math.sqrt(nx * nx + ny * ny + nz * nz) / 2 > TRI_AREA_MIN)) {
        degenerate++;
        addVert(degenerateVerts, base + a);
        addVert(degenerateVerts, base + b);
        addVert(degenerateVerts, base + c);
      }
      for (const [u, v] of [[wa, wb], [wb, wc], [wc, wa]]) {
        const lo = u < v ? u : v, hi = u < v ? v : u;
        const key = lo * EDGE_BASE + hi;
        edges.set(key, (edges.get(key) || 0) + 1);
      }
    }
  }
  for (const [key, hits] of edges) {
    if (hits === 1) boundaryEdges++;
    else if (hits > 2) {
      nonmanifoldEdges++;
      const lo = Math.floor(key / EDGE_BASE), hi = key - lo * EDGE_BASE;
      addVert(nonmanifoldVerts, repOrig[lo]);
      addVert(nonmanifoldVerts, repOrig[hi]);
    }
  }
  return {triangles, degenerate, boundaryEdges, nonmanifoldEdges, degenerateVerts, nonmanifoldVerts};
}

const q5 = x => Math.round((Number(x) || 0) * 1e5);

export function overlapArea(t1, t2) {
  // 分离轴 = 两三角形的 6 条边法线；固定 s1←t1、s2←t2。
  for (const t of [t1, t2]) {
    for (let e = 0; e < 3; e++) {
      const j = e, i = (e + 1) % 3;
      const ex = t[i * 2] - t[j * 2], ey = t[i * 2 + 1] - t[j * 2 + 1];
      let nx = ey, ny = -ex;
      if (nx === 0 && ny === 0) continue;
      const ln = Math.hypot(nx, ny);
      nx /= ln; ny /= ln;
      const px = t[j * 2], py = t[j * 2 + 1];
      let lo1 = Infinity, hi1 = -Infinity, lo2 = Infinity, hi2 = -Infinity;
      for (let k = 0; k < 3; k++) {
        const s1 = nx * (t1[k * 2] - px) + ny * (t1[k * 2 + 1] - py);
        const s2 = nx * (t2[k * 2] - px) + ny * (t2[k * 2 + 1] - py);
        if (s1 < lo1) lo1 = s1;
        if (s1 > hi1) hi1 = s1;
        if (s2 < lo2) lo2 = s2;
        if (s2 > hi2) hi2 = s2;
      }
      if (lo1 >= hi2 - SAT_TOL || lo2 >= hi1 - SAT_TOL) return false;
    }
  }
  return true;
}

function lineHit(p, q, a, b) {
  const qx = q[0] - p[0], qy = q[1] - p[1];
  const bx = b[0] - a[0], by = b[1] - a[1];
  const den = qx * by - qy * bx;
  if (den === 0) return b;
  const t = ((a[0] - p[0]) * by - (a[1] - p[1]) * bx) / den;
  return [p[0] + t * qx, p[1] + t * qy];
}

export function clipArea(t1, t2, polygons=null) {
  const ox = t2[0], oy = t2[1];
  let poly = [[t1[0] - ox, t1[1] - oy], [t1[2] - ox, t1[3] - oy], [t1[4] - ox, t1[5] - oy]];
  const a2 = [[0, 0], [t2[2] - ox, t2[3] - oy], [t2[4] - ox, t2[5] - oy]];
  for (let e = 0; e < 3; e++) {
    const p = a2[e], q = a2[(e + 1) % 3], r = a2[(e + 2) % 3];
    const side = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]);
    if (side === 0) continue;
    const next = [];
    for (let i = 0; i < poly.length; i++) {
      const a = poly[i], b = poly[(i + 1) % poly.length];
      const da = (q[0] - p[0]) * (a[1] - p[1]) - (q[1] - p[1]) * (a[0] - p[0]);
      const db = (q[0] - p[0]) * (b[1] - p[1]) - (q[1] - p[1]) * (b[0] - p[0]);
      if (da * side >= 0) {
        next.push(a);
        if (db * side < 0) next.push(lineHit(p, q, a, b));
      } else if (db * side >= 0) {
        next.push(lineHit(p, q, a, b));
      }
    }
    poly = next;
    if (!poly.length) return 0;
  }
  let s = 0;
  for (let i = 0; i < poly.length; i++) {
    const a = poly[i], b = poly[(i + 1) % poly.length];
    s += a[0] * b[1] - b[0] * a[1];
  }
  if (polygons && Math.abs(s)>2*UV_DEGENERATE_AREA) polygons.push(poly.map(([x,y])=>[x+ox,y+oy]));
  return 0.5 * Math.abs(s);
}

function overlapStats(tris, totalArea, remember) {
  const byMat = new Map();
  for (let i = 0; i < tris.length; i++) {
    const m = tris[i].mat;
    let ids = byMat.get(m);
    if (!ids) byMat.set(m, ids = []);
    ids.push(i);
  }
  const overlapped = new Uint8Array(tris.length);
  let pairs = 0, sharedPairs = 0, pairArea = 0, overlappedTris = 0, overlappedArea = 0;
  for (const ids of byMat.values()) {
    ids.sort((a, b) => tris[a].minU - tris[b].minU || tris[a].minV - tris[b].minV || a - b);
    let active = [];
    for (const i of ids) {
      const di = tris[i];
      active = active.filter(j => tris[j].maxU >= di.minU - EDGE_TOL);
      for (const j of active) {
        const dj = tris[j];
        if (dj.maxV < di.minV - EDGE_TOL || di.maxV < dj.minV - EDGE_TOL) continue;
        if (!overlapArea(di.uv, dj.uv)) continue;
        const ar = clipArea(di.uv, dj.uv);
        if (ar < UV_DUST) continue;
        pairs++;
        remember('UV_OVERLAP', di.face, dj.face);
        pairArea += ar;
        if (di.k0 === dj.k0 || di.k1 === dj.k0 || di.k2 === dj.k0 ||
            di.k0 === dj.k1 || di.k1 === dj.k1 || di.k2 === dj.k1 ||
            di.k0 === dj.k2 || di.k1 === dj.k2 || di.k2 === dj.k2) sharedPairs++;
        if (!overlapped[i]) { overlapped[i] = 1; overlappedTris++; overlappedArea += di.area; }
        if (!overlapped[j]) { overlapped[j] = 1; overlappedTris++; overlappedArea += dj.area; }
      }
      active.push(i);
    }
  }
  const areaFrac = totalArea > 0 ? overlappedArea / totalArea : 0;
  return {
    pairs, sharedPairs, crossPairs: pairs - sharedPairs, overlappedTris,
    pairArea, overlappedArea, areaFrac,
    verdict: areaFrac <= 1e-5 ? 'NO_OVERLAP' : areaFrac <= 1e-3 ? 'DUST' : 'OVERLAP',
  };
}

function quantile(values, p) {
  if (!values.length) return 0;
  return values[Math.min(values.length - 1, Math.floor(values.length * p))];
}

function median(values) {
  if (!values.length) return 0;
  const mid = Math.floor(values.length / 2);
  return values.length % 2 ? values[mid] : (values[mid - 1] + values[mid]) / 2;
}

export function createUvAnalyzer({maxOverlap = MAX_UV_OVERLAP, texSizes = null} = {}) {
  const uvids = new Map();
  const parent = [];
  const find = a => {
    while (parent[a] !== a) { parent[a] = parent[parent[a]]; a = parent[a]; }
    return a;
  };
  const union = (a, b) => {
    const ra = find(a), rb = find(b);
    if (ra !== rb) parent[rb] = ra;
  };
  const keyToId = (px, py, pz, u, v) => {
    const key = q5(px) + ',' + q5(py) + ',' + q5(pz) + '|' + q5(u) + ',' + q5(v);
    let id = uvids.get(key);
    if (id === undefined) {
      id = parent.length;
      parent.push(id);
      uvids.set(key, id);
    }
    return id;
  };
  let triangles = 0, degenerate = 0, areaSum = 0, overlapSkipped = false;
  let minU = Infinity, maxU = -Infinity, minV = Infinity, maxV = -Infinity;
  let worldAreaSum = 0, flipped = 0, outCanvas = 0, needle = 0, distorted = 0;
  let flippedArea = 0, outCanvasArea = 0, needleArea = 0, distortedArea = 0;
  const valid = [];
  const metrics = [];
  // Viewer-only evidence. Keep it out of the exported summary.
  const samples = {};
  // Color priority only. Do not change the inspection verdict or sample limit.
  const heat = new Map();
  // Viewer-only arrays indexed by original triangle ID, including holes without UV.
  const scales = {overlapFaces:new Set()};
  const levels = {UV_OUT_OF_CANVAS:1, UV_DISTORTED:1, UV_NEEDLE:2, UV_DEGENERATE:2, UV_OVERLAP:3, SELFINT_CROSSING:3};
  function remember(code, face, other) {
    if (!face) return;
    if (code==='UV_OVERLAP') {
      scales.overlapFaces.add(face.id);
      if (other) scales.overlapFaces.add(other.id);
    }
    const level = levels[code];
    if (level) {
      heat.set(face.id, Math.max(heat.get(face.id) || 0, level));
      if (other) heat.set(other.id, level);
    }
    const list = samples[code] ??= [];
    if (list.length < 256) list.push(other ? [face, other] : [face]);
  }
  function add(u0, v0, u1, v1, u2, v2, px0, py0, pz0, px1, py1, pz1, px2, py2, pz2, material = -1, face = null) {
    triangles++;
    for (const [u, v] of [[u0, v0], [u1, v1], [u2, v2]]) {
      if (u < minU) minU = u;
      if (u > maxU) maxU = u;
      if (v < minV) minV = v;
      if (v > maxV) maxV = v;
    }
    const k0 = keyToId(px0, py0, pz0, u0, v0);
    const k1 = keyToId(px1, py1, pz1, u1, v1);
    const k2 = keyToId(px2, py2, pz2, u2, v2);
    union(k0, k1); union(k1, k2); union(k0, k2);
    const signed = ((u1 - u0) * (v2 - v0) - (u2 - u0) * (v1 - v0)) / 2;
    const area = Math.abs(signed);
    const e1x = px1 - px0, e1y = py1 - py0, e1z = pz1 - pz0;
    const e2x = px2 - px0, e2y = py2 - py0, e2z = pz2 - pz0;
    const nx = e1y * e2z - e1z * e2y;
    const ny = e1z * e2x - e1x * e2z;
    const nz = e1x * e2y - e1y * e2x;
    const area3 = Math.sqrt(nx * nx + ny * ny + nz * nz) / 2;
    worldAreaSum += area3;
    const edgeU = [u1 - u0, u2 - u1, u0 - u2], edgeV = [v1 - v0, v2 - v1, v0 - v2];
    const longest = Math.max(edgeU[0] * edgeU[0] + edgeV[0] * edgeV[0],
      edgeU[1] * edgeU[1] + edgeV[1] * edgeV[1], edgeU[2] * edgeU[2] + edgeV[2] * edgeV[2]);
    const aspect = area > UV_DEGENERATE_AREA ? longest / (2 * area) : Infinity;
    const isOut = [u0, v0, u1, v1, u2, v2].some(x => !Number.isFinite(x) || x < -UV_CANVAS_EPS || x > 1 + UV_CANVAS_EPS);
    const isFlipped = signed < -UV_DEGENERATE_AREA;
    const isNeedle = aspect > UV_NEEDLE_ASPECT;
    const good = area3 > UV_DEGENERATE_AREA && area > UV_DEGENERATE_AREA;
    const rawRatio = good ? area3 / area : 1;
    if (face) {
      face.uv = [u0,v0,u1,v1,u2,v2];
      if (isFlipped) remember('UV_FLIPPED',face);
      if (isOut) remember('UV_OUT_OF_CANVAS',face);
      if (isNeedle) remember('UV_NEEDLE',face);
      if (area <= UV_DEGENERATE_AREA) remember('UV_DEGENERATE',face);
    }
    metrics.push({face, area3, area, good, rawRatio, isOut, isFlipped, isNeedle, k0, material});
    if (isFlipped) { flipped++; flippedArea += area3; }
    if (isOut) { outCanvas++; outCanvasArea += area3; }
    if (isNeedle) { needle++; needleArea += area3; }
    if (!(area > UV_DEGENERATE_AREA)) { degenerate++; return; }
    areaSum += area;
    if (valid.length < maxOverlap) {
      valid.push({
        face, uv: face?.uv ?? [u0, v0, u1, v1, u2, v2], k0, k1, k2, mat: material, area,
        minU: Math.min(u0, u1, u2), maxU: Math.max(u0, u1, u2),
        minV: Math.min(v0, v1, v2), maxV: Math.max(v0, v1, v2),
      });
    } else overlapSkipped = true;
  }
  function finish(faceCount = triangles) {
    let islands = 0;
    for (let i = 0; i < parent.length; i++) if (parent[i] === i) islands++;
    const boxArea = triangles ? Math.max(0, maxU - minU) * Math.max(0, maxV - minV) : 0;
    const ratios = metrics.filter(m => m.good).map(m => m.rawRatio).sort((a, b) => a - b);
    const ratioMedian = median(ratios);
    scales.stretch = new Float32Array(faceCount);
    scales.density = new Float32Array(faceCount);
    scales.unitsPerUV = Math.sqrt(ratioMedian);
    for (const m of metrics) {
      const rel = m.good && ratioMedian > 0 ? m.rawRatio / ratioMedian : 0;
      if (m.face && rel>0) scales.stretch[m.face.id] = Math.sqrt(rel);
      const isDistorted = (m.good && (rel > UV_DISTORT_RATIO || rel < 1 / UV_DISTORT_RATIO)) ||
        (!m.good && m.area3 > UV_DEGENERATE_AREA);
      if (isDistorted) { remember('UV_DISTORTED',m.face); distorted++; distortedArea += m.area3; }
    }
    const densities = [];
    const islandPx = new Map(), islandWorld = new Map();
    for (const m of metrics) {
      const tex = texSizes?.get(m.material);
      if (!tex || !tex.w || !tex.h || m.area <= UV_DEGENERATE_AREA || m.area3 <= UV_DEGENERATE_AREA) continue;
      const px = m.area * tex.w * tex.h;
      const density = Math.sqrt(px / m.area3);
      densities.push(density);
      if (m.face) scales.density[m.face.id] = density;
      const root = find(m.k0);
      islandPx.set(root, (islandPx.get(root) || 0) + px);
      islandWorld.set(root, (islandWorld.get(root) || 0) + m.area3);
    }
    densities.sort((a, b) => a - b);
    const islandDensities = [...islandPx.entries()].map(([root, px]) => {
      const world = islandWorld.get(root) || 0;
      return {density: world > 1e-9 ? Math.sqrt(px / world) : 0, world};
    }).filter(x => x.world > 1e-9).sort((a, b) => a.density - b.density);
    const islandWorldTotal = islandDensities.reduce((sum, x) => sum + x.world, 0) || worldAreaSum || 1;
    const blurred = islandDensities.filter(x => x.density < UV_BLUR_PX_PER_M);
    const blurAreaPct = 100 * blurred.reduce((sum, x) => sum + x.world, 0) / islandWorldTotal;
    const major = islandDensities.filter(x => 100 * x.world / islandWorldTotal >= UV_MAJOR_ISLAND_AREA_PCT);
    const texel = densities.length ? {
      median: quantile(densities, 0.5), p10: quantile(densities, 0.1), p90: quantile(densities, 0.9),
      spreadX: quantile(densities, 0.9) / Math.max(quantile(densities, 0.1), 1),
      islands: islandDensities.length ? {
        n: islandDensities.length,
        median: quantile(islandDensities.map(x => x.density), 0.5),
        worst: islandDensities[0].density,
        worstMajor: major.length ? major[0].density : null,
        blurred: blurred.length, blurAreaPct,
      } : null,
    } : null;
    const overlap = triangles && !overlapSkipped ? overlapStats(valid, areaSum, remember) : null;
    const groups = new Map();
    scales.islandOf = new Map();
    scales.faceById = [];
    for (const metric of metrics) {
      const {face,k0} = metric;
      if (!face) continue;
      const root = find(k0);
      if (!groups.has(root)) groups.set(root, {faces:[], metrics:[]});
      const group = groups.get(root);
      group.faces.push(face);
      group.metrics.push(metric);
      scales.faceById[face.id] = face;
      scales.islandOf.set(face, group.faces);
    }
    scales.islandStats = new Map();
    let islandId = 0;
    for (const group of groups.values()) {
      let uvArea = 0, worldArea = 0, densityWorld = 0, pixelArea = 0;
      const stretches = [];
      for (const metric of group.metrics) {
        uvArea += metric.area;
        worldArea += metric.area3;
        const tex = texSizes?.get(metric.material);
        if (tex?.w && tex?.h && metric.area > UV_DEGENERATE_AREA) {
          pixelArea += metric.area * tex.w * tex.h;
          densityWorld += metric.area3;
        }
        const stretch = metric.face && scales.stretch[metric.face.id];
        if (stretch > 0) stretches.push(stretch);
      }
      stretches.sort((a, b) => a - b);
      scales.islandStats.set(group.faces, {
        id:++islandId, faces:group.faces.length, uvArea, worldArea,
        stretch:stretches.length ? quantile(stretches, 0.5) : null,
        density:densityWorld > UV_DEGENERATE_AREA ? Math.sqrt(pixelArea / densityWorld) : null,
      });
    }
    const quality = triangles ? {
      flipped, outCanvas, needle, distorted,
      areaFrac: {
        flipped: worldAreaSum ? flippedArea / worldAreaSum : 0,
        outCanvas: worldAreaSum ? outCanvasArea / worldAreaSum : 0,
        needle: worldAreaSum ? needleArea / worldAreaSum : 0,
        distorted: worldAreaSum ? distortedArea / worldAreaSum : 0,
      },
      thresholds: {aspect: UV_NEEDLE_ASPECT, distort: UV_DISTORT_RATIO, canvasEps: UV_CANVAS_EPS},
    } : null;
    return {
      present: triangles > 0,
      triangles,
      degenerate,
      degenerateRatio: triangles ? degenerate / triangles : 0,
      area: areaSum,
      bbox: triangles ? [minU, maxU, minV, maxV] : null,
      coverage: boxArea > 0 ? areaSum / boxArea : 0,
      islands,
      overlapSkipped,
      quality,
      texel,
      overlap,
    };
  }
  return {add, finish, samples, heat, scales};
}

// Fit bounding corners or triangles. OBJ uses a bottom-left UV origin.
export function uvProjection(list, offset, unit, obj) {
  let lo = unit ? 0 : Infinity, bottom = lo, hi = unit ? 1 : -Infinity, top = hi;
  for (const {uv} of list) for (let i=0;i<uv.length;i+=2) {
    lo=Math.min(lo,uv[i]); hi=Math.max(hi,uv[i]);
    bottom=Math.min(bottom,uv[i+1]); top=Math.max(top,uv[i+1]);
  }
  const x=(lo+hi)/2, y=(bottom+top)/2;
  const scale=280/Math.max(1e-12, hi-lo, top-bottom);
  return (a,b) => [offset+160+(a-x)*scale,160+(b-y)*scale*(obj?-1:1)];
}

export function pickUvFace(layers, x, y, project) {
  const inside = (ax,ay,bx,by,cx,cy) => {
    const d = (bx-ax)*(cy-ay)-(by-ay)*(cx-ax);
    if (Math.abs(d) < 1e-9) return false;
    const a = ((bx-x)*(cy-y)-(by-y)*(cx-x))/d;
    const b = ((cx-x)*(ay-y)-(cy-y)*(ax-x))/d;
    return a >= -1e-6 && b >= -1e-6 && a+b <= 1+1e-6;
  };
  for (let l=layers.length-1;l>=0;l--) {
    const {uv,indices,faceIds} = layers[l];
    const n = indices?.length ?? uv.length/2;
    for (let t=n-3;t>=0;t-=3) {
      const a=indices?.[t] ?? t, b=indices?.[t+1] ?? t+1, c=indices?.[t+2] ?? t+2;
      if (a<0 || b<0 || c<0) continue;
      const A=project(uv[a*2],uv[a*2+1]), B=project(uv[b*2],uv[b*2+1]), C=project(uv[c*2],uv[c*2+1]);
      if (inside(A[0],A[1],B[0],B[1],C[0],C[1])) return faceIds?.[t/3] ?? null;
    }
  }
  return null;
}

// A doubling and a halving are equally far from the reference on this scale.
export const UV_RAMP = ['#3544ae','#26bce1','#eff3db','#faaa38','#c52143'];
// Defect heat colors mirror the 3D viewer palette (level 0..3).
export const UV_HEAT_HEX = ['#296899','#ffbf39','#ff405c','#b275ff'];
export function rampPosition(value, reference, octaves=2) {
  if (!(value>0 && reference>0 && Number.isFinite(value) && Number.isFinite(reference))) return null;
  return Math.min(1, Math.max(0, 0.5 + Math.log2(value/reference)/(2*octaves)));
}

export function islandDensity(stat, model, pixels=0) {
  if (model.uvs===undefined) return stat?.density;
  return pixels && stat?.worldArea>UV_DEGENERATE_AREA && stat.uvArea>UV_DEGENERATE_AREA
    ? pixels*Math.sqrt(stat.uvArea/stat.worldArea) : null;
}

// Count affected faces once even when several checks flag the same triangle.
export function islandRows(model, pixels=0) {
  return Array.from(model.uvScales.islandStats, ([chart,stat])=>({
    chart, id:stat.id, stretch:stat.stretch, area:stat.uvArea,
    density:islandDensity(stat,model,pixels),
    overlap:!model.uv?.overlap || !stat.uvArea ? 'unknown' :
      chart.some(f=>model.uvScales.overlapFaces.has(f.id)) ? 'yes' : 'no',
    defects:chart.reduce((n,f)=>n+Number(model.uvHeat.has(f.id)),0)
  }));
}

// Partition expanded display corners without changing original picking IDs.
// Missing-UV triangles follow the valid faces and always belong to the context.
export function partitionIslandCorners(indices, faceIds, selected) {
  let front = 0, back = indices.length;
  for (let i=0;i<indices.length;i+=3) {
    const keep = i/3<faceIds.length && selected.has(faceIds[i/3]);
    const dst = keep ? front : (back-=3);
    if (keep) front+=3;
    indices[dst]=i; indices[dst+1]=i+1; indices[dst+2]=i+2;
  }
  return front;
}

export function filterIslands(rows, {minArea,maxArea,minStretch,maxStretch,overlap}={}) {
  const within = (value,min,max) => (min==null && max==null) ||
    (Number.isFinite(value) && (min==null || value>=min) && (max==null || value<=max));
  return rows.filter(row=>within(row.area,minArea,maxArea) &&
    within(row.stretch,minStretch,maxStretch) && (!overlap || row.overlap===overlap));
}

export function rankIslands(rows, key, ascending=false) {
  return [...rows].sort((a,b)=>{
    const x=a[key], y=b[key];
    // Missing measurements stay last in both directions.
    if (!Number.isFinite(x) || !Number.isFinite(y))
      return Number(Number.isFinite(y))-Number(Number.isFinite(x)) || a.id-b.id;
    return (ascending ? x-y : y-x) || a.id-b.id;
  });
}

export function islandScaleOverlay(scale, model, mode, charts, pixels=0) {
  if (!scale || !charts?.length) return scale;
  const byFace = new Map();
  for (const chart of charts) {
    const stat = model.uvScales?.islandStats?.get(chart);
    const value = mode==='stretch' ? stat?.stretch : islandDensity(stat,model,pixels);
    if (!value) continue;
    for (const face of chart) byFace.set(face.id, value);
  }
  if (!byFace.size) return null;
  const perFace = scale.value;
  scale.value = id => byFace.get(id) ?? perFace(id);
  return scale;
}
export function faceScale(model, mode, pixels=0) {
  const {stretch,density,unitsPerUV} = model.uvScales;
  if (mode==='stretch') return {reference:unitsPerUV>0 ? 1 : 0, value:id=>stretch[id]};
  if (mode!=='density') return null;
  if (model.uvs===undefined) return {reference:model.uv.texel?.median || 0, value:id=>density[id]};
  const reference = unitsPerUV>0 ? pixels/unitsPerUV : 0;
  return {reference, value:id=>stretch[id] ? reference/stretch[id] : 0};
}

// Map strict self-intersection vertex triples onto the UV faces so the 2D
// navigator and island summaries can render the crossing defect heat.
export function markCrossings(analyzer, samples) {
  if (!samples?.length) return 0;
  const byVert = new Map();
  for (const face of analyzer.scales.faceById ?? []) {
    for (const v of face?.verts ?? []) {
      const set = byVert.get(v) ?? new Set();
      set.add(face);
      byVert.set(v, set);
    }
  }
  const list = analyzer.samples.SELFINT_CROSSING ?? (analyzer.samples.SELFINT_CROSSING = []);
  let marked = 0;
  for (const triple of samples) {
    const faceOf = off => {
      const ids = triple.slice(off, off+3);
      for (const face of byVert.get(ids[0]) ?? [])
        if (ids.every(id => face.verts?.includes(id))) return face;
      return null;
    };
    const a = faceOf(0), b = faceOf(3);
    if (!a || !b || a === b || list.length >= 256) continue;
    list.push([a, b]);
    analyzer.heat.set(a.id, 3);
    analyzer.heat.set(b.id, 3);
    const charts = new Set();
    for (const face of [a, b]) {
      const chart = analyzer.scales.islandOf?.get(face);
      if (chart) charts.add(chart);
    }
    for (const chart of charts) {
      const stat = analyzer.scales.islandStats?.get(chart);
      if (stat) stat.crossings = (stat.crossings || 0) + 1;
    }
    marked++;
  }
  return marked;
}


// Position keys recover split GLB vertices. OBJ retains independent position indices.
export function uvBoundaries(scales, xyz, obj=false) {
  const edges = new Map(), byChart = new Map(), keys = [];
  const vertex = id => obj ? id : (keys[id] ??= [0,1,2].map(k=>q5(xyz[id*3+k])).join(','));
  for (const face of scales.faceById) {
    if (!face) continue;
    for (let i=0;i<3;i++) {
      const j=(i+1)%3, a=vertex(face.verts[i]), b=vertex(face.verts[j]);
      if (a===b) continue;
      const key = a<b ? a+'|'+b : b+'|'+a;
      const side = {face,i:a<b?i:j,j:a<b?j:i,forward:a<b};
      const prior = edges.get(key);
      if (prior) prior.push(side);
      else edges.set(key,[side]);
    }
  }
  for (const sides of edges.values()) {
    const [a,b] = sides;
    const paired = sides.length===2 && a.forward!==b.forward && a.face!==b.face;
    const coord = (s,k)=>q5(s.face.uv[2*(k<2?s.i:s.j)+k%2]);
    if (paired && [0,1,2,3].every(k=>coord(a,k)===coord(b,k))) continue;
    const u=a.face.verts[a.i]*3, v=a.face.verts[a.j]*3;
    const length=Math.hypot(xyz[u]-xyz[v],xyz[u+1]-xyz[v+1],xyz[u+2]-xyz[v+2]);
    if (!length) continue;
    const edge = {length,kind:paired?'seam':b?'ambiguous':'open'};
    if (paired) edge.ends=[vertex(a.face.verts[a.i]),vertex(a.face.verts[a.j])];
    for (const side of sides) {
      side.edge=edge;
      side.chart=scales.islandOf.get(side.face);
      if (paired) side.mate=side===a?b:a;
      if (!byChart.has(side.chart)) byChart.set(side.chart,[]);
      byChart.get(side.chart).push(side);
    }
  }
  return byChart;
}

export function boundarySelection(index, charts) {
  const sides=[], seen=new Set(), neighbors=new Map();
  let length=0, open=0, ambiguous=0;
  for (const chart of charts) for (const side of index.get(chart) ?? []) {
    sides.push(side);
    const {edge,mate}=side;
    if (mate && mate.chart!==chart) {
      if (!neighbors.has(mate.chart)) neighbors.set(mate.chart,[]);
      neighbors.get(mate.chart).push(side);
    }
    if (seen.has(edge)) continue;
    seen.add(edge);
    if (mate) length+=edge.length;
    else if (edge.kind==='open') open+=edge.length;
    else ambiguous++;
  }
  return {sides,length,open,ambiguous,neighbors};
}

export function segmentDistance(x,y,[a,b],[c,d]) {
  const dx=c-a, dy=d-b;
  const t=Math.max(0,Math.min(1,((x-a)*dx+(y-b)*dy)/(dx*dx+dy*dy||1)));
  return Math.hypot(x-a-t*dx,y-b-t*dy);
}

// Trace only one oriented chart pair. A junction must agree in geometry
// and on BOTH UV copies. Never choose an arbitrary route through a branch.
export function seamChains(sides, stretch) {
  const graph=new Map(), links=new Map();
  const key=(s,k)=>q5(s.face.uv[s[k]*2])+','+q5(s.face.uv[s[k]*2+1]);
  for (const s of sides) {
    const nodes=['i','j'].map((k,i)=>s.edge.ends[i]+'|'+key(s,k)+'|'+key(s.mate,k));
    links.set(s,nodes);
    for (const node of nodes) {
      if (!graph.has(node)) graph.set(node,[]);
      graph.get(node).push(s);
    }
  }
  const used=new Set(), chains=[];
  function walk(node,side) {
    const start=node, edges=[];
    let length=0;
    while (side && !used.has(side)) {
      used.add(side);
      edges.push(side);
      length+=side.edge.length;
      const [a,b]=links.get(side);
      node=node===a?b:a;
      const next=graph.get(node);
      if (next.length!==2) break;
      side=next[0]===side?next[1]:next[0];
    }
    // Length-weighted median of existing face area stretch along each bank.
    function median(other) {
      const values=[];
      let total=0;
      for (const s of edges) {
        const value=stretch[(other?s.mate:s).face.id];
        if (!(value>0 && Number.isFinite(value))) continue;
        values.push([value,s.edge.length]);
        total+=s.edge.length;
      }
      let acc=0;
      for (const [value,w] of values.sort((a,b)=>a[0]-b[0])) {
        acc+=w;
        if (acc>=total/2) return value;
      }
      return null;
    }
    chains.push({edges,length,closed:start===node,stretch:[median(false),median(true)]});
  }
  for (const [node,list] of graph) if (list.length!==2)
    for (const side of list) if (!used.has(side)) walk(node,side);
  for (const [s,[node]] of links) if (!used.has(s)) walk(node,s);
  chains.sort((a,b)=>b.length-a.length);
  const shared=chains.reduce((sum,c)=>sum+c.length,0);
  return {chains,shared,continuity:shared?chains[0].length/shared:0};
}

// Least-squares rigid UV alignment of B onto A, no reflection or rescaling.
export function seamAlignment(edges) {
  const pairs=[];
  let ax=0,ay=0,bx=0,by=0,total=0;
  for (const s of edges) for (const k of ['i','j']) {
    const a=s.face.uv,b=s.mate.face.uv,i=s[k]*2,j=s.mate[k]*2,w=s.edge.length;
    pairs.push([a[i],a[i+1],b[j],b[j+1],w]);
    ax+=a[i]*w; ay+=a[i+1]*w; bx+=b[j]*w; by+=b[j+1]*w; total+=w;
  }
  if (!total) return null;
  ax/=total; ay/=total; bx/=total; by/=total;
  let dot=0,cross=0;
  for (const [x,y,u,v,w] of pairs) {
    dot+=w*((u-bx)*(x-ax)+(v-by)*(y-ay));
    cross+=w*((u-bx)*(y-ay)-(v-by)*(x-ax));
  }
  const norm=Math.hypot(dot,cross);
  if (!(norm>0)) return null;
  const c=dot/norm,s=cross/norm;
  const transform=(u,v)=>[ax+c*(u-bx)-s*(v-by),ay+s*(u-bx)+c*(v-by)];
  let error=0;
  for (const [x,y,u,v,w] of pairs) {
    const [a,b]=transform(u,v);
    error+=w*((a-x)**2+(b-y)**2);
  }
  return {transform,rms:Math.sqrt(error/total)};
}

// Diffuse displacement, not coordinates. Each pass extends influence
// by at most one mesh edge. Seam nodes are fixed Dirichlet constraints.
function diffuse(chart,key,targets,transform,passes,strength) {
  const nodes=new Map();
  for (const face of chart) {
    const tri=[0,1,2].map(i=>{
      const id=key(face,i);
      if (!nodes.has(id)) {
        const p=transform(face.uv[2*i],face.uv[2*i+1]), q=targets.get(id)??p;
        nodes.set(id,{d:[q[0]-p[0],q[1]-p[1]],adj:new Set()});
      }
      return nodes.get(id);
    });
    for (const u of tri) for (const v of tri) if (u!==v) u.adj.add(v);
  }
  const free=[...nodes].filter(([id,u])=>!targets.has(id) && u.adj.size);
  for (let pass=0;pass<passes;pass++) {
    for (const [,u] of free) {
      let x=0,y=0;
      for (const v of u.adj) {x+=v.d[0];y+=v.d[1];}
      u.next=[x/u.adj.size,y/u.adj.size];
    }
    for (const [,u] of free) u.d=u.next;
  }
  return new Map(free.map(([id,u])=>[id,u.d.map(x=>x*strength)]));
}

// Preview only. Measure rigid A/B intersections separately from the winding
// changes caused by snapping both banks to the midpoint of each matched pair.
export function joinRisk(a,b,chain,fit,xyz,obj=false,draw=false,budget=2000000,mode=null,passes=4,strength=1) {
  if (!fit || a.length+b.length>budget) return null;
  const key=(face,i)=>{
    const id=face.verts[i];
    const pos=obj?id:[0,1,2].map(k=>q5(xyz[id*3+k])).join(',');
    return pos+'|'+q5(face.uv[2*i])+','+q5(face.uv[2*i+1]);
  };
  const targets=[new Map(),new Map()];
  const point=(s,k)=>s.face.uv.slice(2*s[k],2*s[k]+2);
  for (const s of chain.edges) for (const k of ['i','j']) {
    const p=point(s,k),q=fit.transform(...point(s.mate,k));
    const mid=[(p[0]+q[0])/2,(p[1]+q[1])/2];
    for (const [bank,side] of [s,s.mate].entries()) {
      const node=key(side.face,side[k]), old=targets[bank].get(node);
      if (old && Math.hypot(old[0]-mid[0],old[1]-mid[1])>1e-5) return null;
      targets[bank].set(node,mid);
    }
  }
  const offsets=mode==='relax' ? [diffuse(a,key,targets[0],(x,y)=>[x,y],passes,strength),
    diffuse(b,key,targets[1],fit.transform,passes,strength)] : null;
  const charts=mode && draw?[[],[]]:null, mapped=charts?new Map():null;
  let change=0;
  const signed=t=>((t[2]-t[0])*(t[5]-t[1])-(t[3]-t[1])*(t[4]-t[0]))/2;
  const bounds=[], polygons=draw?[]:null;
  let flips=0,collapsed=0,degenerate=0,area=0,pairs=0;
  const sizes=[0,0];
  for (const [bank,chart] of [a,b].entries()) for (const f of chart) {
    const uv=[],snapped=[];
    for (let i=0;i<3;i++) {
      const x=f.uv[i*2],y=f.uv[i*2+1],p=bank?fit.transform(x,y):[x,y];
      uv.push(...p);
      const id=key(f,i),d=offsets?.[bank].get(id);
      snapped.push(...(d?[p[0]+d[0],p[1]+d[1]]:targets[bank].get(id)??p));
    }
    const before=signed(uv);
    if (mode) {
      if (mode!=='rigid') uv.splice(0,6,...snapped);
      charts?.[bank].push({uv});
      mapped?.set(f,uv);
    }
    const after=signed(mode?uv:snapped);
    if (Math.abs(before)<=UV_DEGENERATE_AREA) {degenerate++;continue;}
    if (Math.abs(after)<=UV_DEGENERATE_AREA) collapsed++;
    else if (before*after<0) flips++;
    if (mode) change+=Math.abs(Math.abs(after)-Math.abs(before));
    sizes[bank]+=Math.abs(before);
    bounds.push({uv,bank,x:Math.min(uv[0],uv[2],uv[4]),r:Math.max(uv[0],uv[2],uv[4]),
      y:Math.min(uv[1],uv[3],uv[5]),t:Math.max(uv[1],uv[3],uv[5])});
  }
  if (!Math.min(...sizes)) return null;
  bounds.sort((u,v)=>u.x-v.x);
  const active=[[],[]];
  for (const u of bounds) {
    const list=active[1-u.bank];
    for (let i=list.length-1;i>=0;i--) {
      if (--budget<0) return null;
      const v=list[i];
      if (v.r<=u.x) {list[i]=list[list.length-1];list.pop();continue;}
      if (v.t<=u.y || u.t<=v.y) continue;
      // Limit retained polygon data independently of the numerical sum.
      const overlap=clipArea(u.uv,v.uv,polygons?.length>=20000 ? null : polygons);
      if (overlap>UV_DEGENERATE_AREA) {area+=overlap;pairs++;}
    }
    active[u.bank].push(u);
  }
  const preview=mode?{charts,mapped,distortion:change/(sizes[0]+sizes[1])}:{};
  return {...preview,flips,collapsed,degenerate,area,pairs,ratio:area/Math.min(...sizes),polygons};
}

export function compareJoins(a,b) {
  const risk=r=>r?(r.flips+r.collapsed+r.degenerate):0;
  const ratio=r=>r?.ratio??0;
  return risk(a.risk)-risk(b.risk) || ratio(a.risk)-ratio(b.risk) ||
    b.chain.length-a.chain.length || (a.fit?.rms??0)-(b.fit?.rms??0);
}

// Closed-loop join experiment. Test a candidate against post-snap self overlap,
// every other island (third-party conflicts), distortion and texture direction,
// then accept it with explicit UV updates or drop it unchanged (rollback = no update).
export const JOIN_DEFAULTS = {
  maxRatio: 0.002,        // cross-bank / third-party overlap area ÷ smaller island UV area
  maxDistortion: 0.05,    // sum of absolute face area changes ÷ total area
  maxFaceRatio: 2,        // worst single face area ratio (or its inverse)
  maxRotateDeg: 15,       // rigid rotation of the moved bank (texture direction shift)
  maxLocalDeg: 15,        // snap-induced face direction change on the fixed bank
};

const triSigned = uv => ((uv[2]-uv[0])*(uv[5]-uv[1])-(uv[3]-uv[1])*(uv[4]-uv[0]))/2;

function chartArea(chart) {
  let sum=0;
  for (const f of chart) sum+=Math.abs(triSigned(f.uv));
  return sum;
}

export function joinBenefit(chain,a,b) {
  const scale=Math.sqrt(Math.min(chartArea(a),chartArea(b)));
  return scale>0 ? chain.length/scale : 0;
}

export function rigidRotationDeg(fit) {
  if (!fit) return null;
  const o=fit.transform(0,0), x=fit.transform(1,0);
  return Math.atan2(x[1]-o[1], x[0]-o[0])*180/Math.PI;
}

// Conservative AABB sweep over arbitrary UV triangles; every pair is counted once.
function overlapSweep(list,others,{budget=Infinity}={}) {
  const self=!others || others===list;
  const box=(t,side)=>{const u=t.uv; return {uv:u,src:t,side,
    x:Math.min(u[0],u[2],u[4]),r:Math.max(u[0],u[2],u[4]),
    y:Math.min(u[1],u[3],u[5]),t:Math.max(u[1],u[3],u[5])};};
  const all=self ? list.map(t=>box(t,0)) : list.map(t=>box(t,0)).concat(others.map(t=>box(t,1)));
  all.sort((p,q)=>p.x-q.x);
  const active=[];
  let area=0,pairs=0;
  for (const u of all) {
    for (let i=active.length-1;i>=0;i--) {
      if (--budget<0) return null;
      const v=active[i];
      if (v.r<=u.x) {active[i]=active[active.length-1];active.pop();continue;}
      if (!self && v.side===u.side) continue;
      if (v.t<=u.y || u.t<=v.y) continue;
      const overlap=clipArea(u.uv,v.uv);
      if (overlap>UV_DEGENERATE_AREA) {area+=overlap;pairs++;}
    }
    active.push(u);
  }
  return {area,pairs,budget};
}

function faceDirection(uv) { return Math.atan2(uv[3]-uv[1], uv[2]-uv[0]); }

function directionShift(chart,mapped) {
  let sum=0, weight=0, worst=0;
  for (const f of chart) {
    const after=mapped.get(f);
    if (!after) continue;
    const w=Math.abs(triSigned(f.uv));
    if (!(w>UV_DEGENERATE_AREA)) continue;
    const raw=faceDirection(after)-faceDirection(f.uv);
    const deg=Math.abs(Math.atan2(Math.sin(raw),Math.cos(raw)))*180/Math.PI;
    sum+=w*deg; weight+=w;
    if (deg>worst) worst=deg;
  }
  return weight ? {mean:sum/weight,max:worst} : {mean:0,max:0};
}

function faceRatios(chart,mapped) {
  let worst=1, before=0, change=0;
  for (const f of chart) {
    const after=mapped.get(f);
    if (!after) continue;
    const b=Math.abs(triSigned(f.uv)), a=Math.abs(triSigned(after));
    if (!(b>UV_DEGENERATE_AREA)) continue;
    before+=b; change+=Math.abs(a-b);
    if (!(a>UV_DEGENERATE_AREA)) {worst=Infinity;continue;}
    const ratio=a/b;
    worst=Math.max(worst,ratio,1/ratio);
  }
  return {worst,change:before>0?change/before:0};
}

function trialOnce(a,b,chain,fit,xyz,options={}) {
  const {obj=false, budget=2000000, others=null, adjacent=null, mode='snap',
    passes=4, strength=1} = options;
  const limits={...JOIN_DEFAULTS, ...(options.limits??{})};
  if (!fit) return {accepted:false, reasons:['no-fit'], metrics:null, updates:null};
  // draw=true keeps joinRisk's mapped UV table; trial needs it, overlays are ignored.
  const risk=joinRisk(a,b,chain,fit,xyz,obj,true,budget,mode,passes,strength);
  if (!risk) return {accepted:false, reasons:['unchecked'], metrics:null, updates:null};
  const mapped=risk.mapped, bankTris=[[],[]], mappedTris=[];
  for (const [bank,chart] of [a,b].entries()) for (const f of chart) {
    const uv=mapped.get(f);
    if (!uv) continue;
    const item={uv};
    bankTris[bank].push(item);
    mappedTris.push(item);
  }
  let left=budget;
  const selfA=overlapSweep(bankTris[0],bankTris[0],{budget:left});
  if (!selfA) return {accepted:false, reasons:['budget'], metrics:null, updates:null};
  left=selfA.budget;
  const selfB=overlapSweep(bankTris[1],bankTris[1],{budget:left});
  if (!selfB) return {accepted:false, reasons:['budget'], metrics:null, updates:null};
  left=selfB.budget;
  let third=null;
  if (others!=null) {
    third=overlapSweep(mappedTris,others,{budget:left});
    if (!third) return {accepted:false, reasons:['budget'], metrics:null, updates:null};
    left=third.budget;
  }
  // Adjacent islands share seam edges with the joined pair: their strip overlap
  // is reported separately instead of being treated as a remote collision.
  let neighbor=null;
  if (adjacent!=null) {
    neighbor=overlapSweep(mappedTris,adjacent,{budget:left});
    if (!neighbor) return {accepted:false, reasons:['budget'], metrics:null, updates:null};
    left=neighbor.budget;
  }
  const areaA=chartArea(a), areaB=chartArea(b), smaller=Math.min(areaA,areaB);
  if (!(smaller>UV_DEGENERATE_AREA))
    return {accepted:false, reasons:['degenerate-island'], metrics:null, updates:null};
  const shiftA=directionShift(a,mapped), shiftB=directionShift(b,mapped);
  const ratiosA=faceRatios(a,mapped), ratiosB=faceRatios(b,mapped);
  const rotationDeg=rigidRotationDeg(fit);
  const selfArea=selfA.area+selfB.area;
  const thirdArea=third ? third.area : 0;
  const neighborArea=neighbor ? neighbor.area : 0;
  const metrics={
    seam:chain.length, areaA, areaB, gain:chain.length/Math.sqrt(smaller),
    flips:risk.flips, collapsed:risk.collapsed, degenerate:risk.degenerate,
    area:risk.area, pairs:risk.pairs, ratio:risk.ratio,
    selfArea, selfPairs:selfA.pairs+selfB.pairs, selfRatio:selfArea/smaller,
    thirdArea, thirdPairs:third ? third.pairs : 0, thirdRatio:thirdArea/smaller,
    neighborArea, neighborPairs:neighbor ? neighbor.pairs : 0, neighborRatio:neighborArea/smaller,
    distortion:risk.distortion,
    maxFaceRatio:Math.max(ratiosA.worst,ratiosB.worst),
    rotationDeg, directionA:shiftA, directionB:shiftB,
  };
  const reasons=[];
  if (metrics.flips>0) reasons.push('flip');
  if (metrics.collapsed>0) reasons.push('collapse');
  if (metrics.ratio>limits.maxRatio) reasons.push('overlap');
  if (metrics.selfRatio>limits.maxRatio) reasons.push('self-overlap');
  if (third && metrics.thirdRatio>limits.maxRatio) reasons.push('third-party');
  if (metrics.distortion>limits.maxDistortion) reasons.push('distortion');
  if (metrics.maxFaceRatio>limits.maxFaceRatio) reasons.push('face-distortion');
  if (Math.abs(rotationDeg)>limits.maxRotateDeg) reasons.push('rotation');
  if (shiftA.mean>limits.maxLocalDeg) reasons.push('local-direction');
  const updates=[...mapped].map(([face,uv])=>({face,uv:[...uv]}));
  const accepted=reasons.length===0;
  return {accepted, reasons, metrics, updates:accepted ? updates : null};
}

// mode:'auto' keeps midpoint snap as the first choice, then searches the local
// relaxation grid and returns the accepted result with the least worst-face change.
export function joinTrial(a,b,chain,fit,xyz,options={}) {
  if ((options.mode??'snap')!=='auto') return trialOnce(a,b,chain,fit,xyz,options);
  const snap=trialOnce(a,b,chain,fit,xyz,{...options, mode:'snap'});
  if (snap.accepted || snap.reasons.includes('budget'))
    return {...snap, chosen:snap.accepted ? {mode:'snap',passes:0,strength:0,tried:1} : null};
  const passesList=options.searchPasses??[1,2,4,8];
  const strengths=options.searchStrengths??[0.25,0.5,1];
  let best=null, tried=1;
  for (const passes of passesList) {
    for (const strength of strengths) {
      const t=trialOnce(a,b,chain,fit,xyz,{...options, mode:'relax', passes, strength});
      tried++;
      if (t.reasons.includes('budget')) break;
      if (!t.accepted) continue;
      if (!best || t.metrics.maxFaceRatio<best.metrics.maxFaceRatio ||
          (t.metrics.maxFaceRatio===best.metrics.maxFaceRatio &&
           t.metrics.distortion<best.metrics.distortion))
        best={...t, chosen:{mode:'relax',passes,strength,tried}};
    }
  }
  return best ?? {...snap, reasons:snap.reasons, chosen:null, tried};
}

export const JOIN_STRATEGIES=['longest','lowRisk','gain'];

export function compareJoinCandidates(strategy,x,y) {
  if (strategy==='longest') return y.chain.length-x.chain.length || compareJoins(x,y);
  if (strategy==='lowRisk') return compareJoins(x,y) || y.chain.length-x.chain.length;
  if (strategy==='gain') {
    const benefit=c=>Number.isFinite(c.benefit) ? c.benefit :
      (c.a && c.b ? joinBenefit(c.chain,c.a,c.b) : 0);
    return benefit(y)-benefit(x) || compareJoins(x,y);
  }
  throw new Error('unknown join strategy: '+strategy);
}

// Trial → accept → update working UV, or reject → keep original UV untouched.
// Islands stay single-use: a chart that already joined is skipped by later candidates.
export function runJoinPlan(charts,candidates,xyz,options={}) {
  const strategy=options.strategy??'lowRisk';
  const trialOptions={...options.trial};
  if (!('obj' in trialOptions)) trialOptions.obj=options.obj??false;
  if (!('budget' in trialOptions)) trialOptions.budget=options.budget??2000000;
  const idOf=options.idOf ?? (chart=>charts.indexOf(chart)+1);
  const current=new Map(), used=new Set(), decisions=[], accepted=[];
  const uvOf=f=>current.get(f)??f.uv;
  const sorted=[...candidates].sort((x,y)=>compareJoinCandidates(strategy,x,y));
  for (const c of sorted) {
    const row={a:c.a, b:c.b, aId:idOf(c.a), bId:idOf(c.b), chain:c.chain, length:c.chain.length};
    if (used.has(c.a) || used.has(c.b)) {
      decisions.push({...row, status:'skipped', reasons:['island-merged'], trial:null});
      continue;
    }
    const fit=c.fit ?? seamAlignment(c.chain.edges);
    row.fit=fit;
    if (!fit) {
      decisions.push({...row, status:'rejected', reasons:['no-fit'], trial:null});
      continue;
    }
    let others=null;
    if (options.checkThirdParty!==false) {
      others=[];
      for (const chart of charts) {
        if (chart===c.a || chart===c.b) continue;
        for (const f of chart) others.push({uv:uvOf(f)});
      }
    }
    const trial=joinTrial(c.a,c.b,c.chain,fit,xyz,{...trialOptions, others});
    row.trial=trial;
    if (trial.accepted) {
      for (const {face,uv} of trial.updates) current.set(face,uv);
      used.add(c.a); used.add(c.b);
      row.status='accepted';
      accepted.push(row);
    } else {
      row.status='rejected';
      row.reasons=trial.reasons;
    }
    decisions.push(row);
  }
  const acceptedMetrics=accepted.map(r=>r.trial.metrics);
  const summary={
    strategy,
    islandsBefore:charts.length,
    islandsAfter:charts.length-accepted.length,
    accepted:accepted.length,
    rejected:decisions.filter(d=>d.status==='rejected').length,
    skipped:decisions.filter(d=>d.status==='skipped').length,
    seamRemoved:accepted.reduce((s,r)=>s+r.length,0),
    maxRotationDeg:acceptedMetrics.reduce((m,x)=>Math.max(m,Math.abs(x.rotationDeg)),0),
    maxFaceRatio:acceptedMetrics.reduce((m,x)=>Math.max(m,x.maxFaceRatio),1),
    maxDistortion:acceptedMetrics.reduce((m,x)=>Math.max(m,x.distortion),0),
    maxRatio:acceptedMetrics.reduce((m,x)=>Math.max(m,x.ratio),0),
    selfArea:acceptedMetrics.reduce((s,x)=>s+x.selfArea,0),
    thirdArea:acceptedMetrics.reduce((s,x)=>s+x.thirdArea,0),
    flips:acceptedMetrics.reduce((s,x)=>s+x.flips,0),
    collapsed:acceptedMetrics.reduce((s,x)=>s+x.collapsed,0),
  };
  return {strategy, decisions, accepted, summary};
}

// Only compare closed seams. Rigid alignment is the no-join fallback.
export async function adaptiveJoin(rigid,snap,trial) {
  if (!rigid || !snap) return null;
  const limit=Math.min(rigid.area,snap.area)+UV_DEGENERATE_AREA;
  const reject=r=>!r?'unchecked':r.flips?'flips':r.collapsed?'collapsed':r.area>limit?'overlap':null;
  const result={best:reject(snap)?rigid:snap,total:0,flips:0,collapsed:0,overlap:0,unchecked:0};
  for (const passes of [1,2,4,8]) for (const strength of [0.25,0.5,1]) {
    const r=await trial(passes,strength,result.total);
    result.total++;
    const reason=reject(r);
    if (reason) {result[reason]++;continue;}
    const best=result.best,delta=r.area-best.area;
    if (best===rigid || delta < -UV_DEGENERATE_AREA ||
        (Math.abs(delta)<=UV_DEGENERATE_AREA && r.distortion<best.distortion))
      Object.assign(result,{best:r,passes,strength});
  }
  return result;
}

// 0 trial, 1 residual risk, 2 no join, 3 incomplete. Never count a rigid fallback.
export function joinCategory(result,rigid) {
  if (!result || result.unchecked) return 3;
  if (result.best===rigid) return 2;
  return result.best.area>UV_DEGENERATE_AREA || result.best.degenerate ? 1 : 0;
}

// Cross-group overlap over a flat [{uv,group}] list; pairs in the same group are ignored.
function groupOverlapArea(entries,budget) {
  const all=entries.map(t=>{const u=t.uv; return {uv:u,group:t.group,
    x:Math.min(u[0],u[2],u[4]),r:Math.max(u[0],u[2],u[4]),
    y:Math.min(u[1],u[3],u[5]),t:Math.max(u[1],u[3],u[5])};});
  all.sort((p,q)=>p.x-q.x);
  const active=[];
  let area=0;
  for (const u of all) {
    for (let i=active.length-1;i>=0;i--) {
      if (--budget<0) return null;
      const v=active[i];
      if (v.r<=u.x) {active[i]=active[active.length-1];active.pop();continue;}
      if (v.group===u.group) continue;
      if (v.t<=u.y || u.t<=v.y) continue;
      const overlap=clipArea(u.uv,v.uv);
      if (overlap>UV_DEGENERATE_AREA) area+=overlap;
    }
    active.push(u);
  }
  return area;
}

// Closed loop with re-discovery: after each accepted merge the combined island is
// re-screened against every remaining island through the boundary side index,
// so chained merges and seams formed by two previously separate charts are found.
export function runJoinLoop(charts,index,stretch,xyz,options={}) {
  const strategy=options.strategy??'lowRisk';
  const trialOptions={...options.trial};
  if (!('obj' in trialOptions)) trialOptions.obj=options.obj??false;
  if (!('budget' in trialOptions)) trialOptions.budget=options.budget??2000000;
  const obj=trialOptions.obj, budget=trialOptions.budget;
  const idOf=options.idOf ?? (chart=>charts.indexOf(chart)+1);
  const current=new Map(), cache=new Map(), rejected=new Set(), history=[];
  const decisions=[], accepted=[];
  const idKey=chart=>String(idOf(chart));
  const labelOf=group=>group.members.map(idKey)
    .sort((a,b)=>(Number(a)-Number(b))||a.localeCompare(b)).join('+');
  const cloneFor=face=>{
    const uv=current.get(face);
    return uv ? {...face, uv, _src:face} : face;
  };
  let groups=charts.map(chart=>({members:[chart], faces:chart, label:idKey(chart)}));
  const maxMerges=options.maxMerges ?? charts.length-1;
  const maxBacktracks=options.maxBacktracks ?? 4;
  const unresolvedTol=(options.maxUnresolvedRatio ?? JOIN_DEFAULTS.maxRatio) *
    Math.max(UV_DEGENERATE_AREA, charts.reduce((sum,chart)=>sum+chartArea(chart),0));

  function discover() {
    const owner=new Map();
    for (const [gi,g] of groups.entries()) for (const chart of g.members) owner.set(chart,gi);
    const out=[];
    for (const [gi,g] of groups.entries()) {
      const neighbors=new Map();
      for (const chart of g.members) for (const side of index.get(chart) ?? []) {
        const mateChart=side.mate?.chart;
        const hi=mateChart ? owner.get(mateChart) : undefined;
        if (hi===undefined || hi===gi) continue;
        if (!neighbors.has(hi)) neighbors.set(hi,[]);
        neighbors.get(hi).push(side);
      }
      for (const [hi,raw] of neighbors) {
        if (hi<=gi) continue;
        const sides=raw.map(s=>({...s, face:cloneFor(s.face),
          mate:{...s.mate, face:cloneFor(s.mate.face)}}));
        const aLabel=labelOf(g), bLabel=labelOf(groups[hi]);
        const pairKey=aLabel<bLabel ? aLabel+':'+bLabel : bLabel+':'+aLabel;
        for (const chain of seamChains(sides,stretch).chains) {
          const fit=seamAlignment(chain.edges);
          if (!fit) continue;
          const sig=pairKey+'|'+chain.edges.map(s=>
            `${s.face.id}:${s.i}:${s.j}<->${s.mate.face.id}:${s.mate.i}:${s.mate.j}`).sort().join(';');
          if (!rejected.has(sig)) out.push({gi,hi,chain,fit,sig});
        }
      }
    }
    return out;
  }

  function overlapBetweenGroups(uvOf) {
    if (groups.length<2) return 0;
    const entries=[];
    for (const [gi,g] of groups.entries()) for (const face of g.faces)
      entries.push({uv:uvOf(face), group:gi});
    const value=groupOverlapArea(entries,budget*4);
    return value===null ? Infinity : value;
  }

  let backtracks=0;
  for (;;) {
    while (accepted.length<maxMerges) {
      const candidates=discover();
      if (!candidates.length) break;
      for (const c of candidates) {
        let cached=cache.get(c.sig);
        if (!cached) {
          const gFaces=groups[c.gi].faces.map(cloneFor);
          const hFaces=groups[c.hi].faces.map(cloneFor);
          const smaller=Math.min(chartArea(gFaces),chartArea(hFaces));
          const benefit=smaller>0 ? c.chain.length/Math.sqrt(smaller) : 0;
          const risk=joinRisk(gFaces,hFaces,c.chain,c.fit,xyz,obj,false,budget);
          cached={benefit,risk};
          cache.set(c.sig,cached);
        }
        c.benefit=cached.benefit;
        c.risk=cached.risk;
      }
      candidates.sort((x,y)=>compareJoinCandidates(strategy,x,y));
      let merged=null;
      for (const c of candidates) {
        const g=groups[c.gi], h=groups[c.hi];
        const gFaces=g.faces.map(cloneFor), hFaces=h.faces.map(cloneFor);
        let others=null, adjacent=null;
        if (options.checkThirdParty!==false) {
          const owner=new Map();
          for (const [oi,og] of groups.entries()) for (const chart of og.members) owner.set(chart,oi);
          const near=new Set();
          for (const chart of [...g.members,...h.members])
            for (const side of index.get(chart) ?? []) {
              const mateChart=side.mate?.chart;
              const oi=mateChart ? owner.get(mateChart) : undefined;
              if (oi!==undefined && oi!==c.gi && oi!==c.hi) near.add(oi);
            }
          others=[]; adjacent=[];
          for (const [oi,other] of groups.entries()) {
            if (oi===c.gi || oi===c.hi) continue;
            const target=near.has(oi) ? adjacent : others;
            for (const face of other.faces) target.push({uv:current.get(face) ?? face.uv});
          }
        }
        const trial=joinTrial(gFaces,hFaces,c.chain,c.fit,xyz,{...trialOptions, others, adjacent});
        const row={aId:g.label, bId:h.label, chain:c.chain, length:c.chain.length,
          neighborArea:trial.metrics?.neighborArea ?? 0, trial};
        if (trial.accepted) {
          const undo=[];
          for (const u of trial.updates) {
            const face=u.face._src ?? u.face;
            undo.push([face, current.has(face) ? current.get(face) : null]);
            current.set(face, u.uv);
          }
          const before=groups;
          const combined={members:[...g.members,...h.members], faces:[...g.faces,...h.faces]};
          combined.label=labelOf(combined);
          groups=[...groups.filter(group=>group!==g && group!==h), combined];
          row.status='accepted';
          decisions.push(row);
          accepted.push(row);
          history.push({before, undo, sig:c.sig, row});
          merged=combined;
          break;
        }
        rejected.add(c.sig);
        row.status='rejected';
        row.reasons=trial.reasons;
        decisions.push(row);
      }
      if (!merged) break;
    }

    const unresolved=overlapBetweenGroups(face=>current.get(face) ?? face.uv);
    const baseline=overlapBetweenGroups(face=>face.uv);
    const added=Math.max(0, unresolved-baseline);
    if (added<=unresolvedTol || !history.length || backtracks>=maxBacktracks) {
      const metrics=accepted.map(row=>row.trial.metrics);
      return {
        strategy, decisions, accepted, groups, uv:current,
        summary:{
          strategy,
          islandsBefore:charts.length,
          islandsAfter:groups.length,
          accepted:accepted.length,
          rejected:decisions.filter(d=>d.status==='rejected'||d.status==='reverted').length,
          reverted:decisions.filter(d=>d.status==='reverted').length,
          backtracks,
          seamRemoved:accepted.reduce((sum,row)=>sum+row.length,0),
          maxRotationDeg:metrics.reduce((m,x)=>Math.max(m,Math.abs(x.rotationDeg)),0),
          maxFaceRatio:metrics.reduce((m,x)=>Math.max(m,x.maxFaceRatio),1),
          maxDistortion:metrics.reduce((m,x)=>Math.max(m,x.distortion),0),
          maxRatio:metrics.reduce((m,x)=>Math.max(m,x.ratio),0),
          selfArea:metrics.reduce((sum,x)=>sum+x.selfArea,0),
          thirdArea:metrics.reduce((sum,x)=>sum+x.thirdArea,0),
          neighborArea:metrics.reduce((sum,x)=>sum+x.neighborArea,0),
          unresolvedOverlap:unresolved===null ? Infinity : unresolved,
          baselineOverlap:baseline===null ? Infinity : baseline,
          flips:metrics.reduce((sum,x)=>sum+x.flips,0),
          collapsed:metrics.reduce((sum,x)=>sum+x.collapsed,0),
        },
      };
    }

    // Greedy order painted the atlas into residual overlap: roll the last merge
    // back, remember its signature as rejected and let discovery pick another way.
    const frame=history.pop();
    for (const [face,prev] of frame.undo)
      prev===null ? current.delete(face) : current.set(face,prev);
    groups=frame.before;
    accepted.pop();
    rejected.add(frame.sig);
    const at=decisions.indexOf(frame.row);
    if (at>=0) decisions.splice(at,1);
    decisions.push({...frame.row, status:'reverted', reasons:['unresolved-overlap']});
    backtracks++;
  }
}
