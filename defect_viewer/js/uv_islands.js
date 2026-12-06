// 2D UV ↔ 3D 选岛的纯函数层（2026-12-06）。
// 岛口径与 glb_uv_peek.py 一致：一条 UV 边的两个角点键 = (位置, UV)；
// 只有两端键都相同的两条边才属于同一岛。仅用 UV 坐标会把不同位置的重复 UV
// 并成一个岛（芳乃私服实测 382 vs 读数 390），所以位置必须进键。
const Q = v => Math.round((Number(v) || 0) * 1e5);

export function computeUvIslands(d = {}) {
  const idx = d.indices || [], pos = d.positions || [], uvs = d.uvs || [];
  const n = Math.floor(idx.length / 3);
  if (!n) return { tri: null, count: 0, counts: [] };
  const parent = new Int32Array(n);
  for (let i = 0; i < n; i++) parent[i] = i;
  const find = a => {
    while (parent[a] !== a) { parent[a] = parent[parent[a]]; a = parent[a]; }
    return a;
  };
  const union = (a, b) => {
    const ra = find(a), rb = find(b);
    if (ra !== rb) parent[rb] = ra;
  };
  const keyOf = k => `${Q(pos[k * 3])},${Q(pos[k * 3 + 1])},${Q(pos[k * 3 + 2])},`
              + `${Q(uvs[k * 2])},${Q(uvs[k * 2 + 1])}`;
  const edge = new Map();
  for (let t = 0; t < n; t++) {
    const ks = [keyOf(idx[t * 3]), keyOf(idx[t * 3 + 1]), keyOf(idx[t * 3 + 2])];
    for (const [a, b] of [[0, 1], [1, 2], [2, 0]]) {
      const k = ks[a] < ks[b] ? ks[a] + '|' + ks[b] : ks[b] + '|' + ks[a];
      const prev = edge.get(k);
      if (prev === undefined) edge.set(k, t);
      else union(t, prev);
    }
  }
  const rootToId = new Map(), tri = new Uint32Array(n), counts = [];
  for (let t = 0; t < n; t++) {
    const root = find(t);
    let id = rootToId.get(root);
    if (id === undefined) { id = rootToId.size; rootToId.set(root, id); counts.push(0); }
    tri[t] = id; counts[id]++;
  }
  return { tri, count: counts.length, counts };
}

/** 2D UV 命中：u/v 是 UV 空间坐标；退化三角形不参与拾取。返回三角形下标或 -1。 */
export function hitUvTriangle(d = {}, u, v) {
  const idx = d.indices || [], uv = d.uvs || [];
  const inside = (ax, ay, bx, by, cx, cy) => {
    const d1 = (bx - ax) * (v - ay) - (by - ay) * (u - ax);
    const d2 = (cx - bx) * (v - by) - (cy - by) * (u - bx);
    const d3 = (ax - cx) * (v - cy) - (ay - cy) * (u - cx);
    return (d1 >= 0 && d2 >= 0 && d3 >= 0) || (d1 <= 0 && d2 <= 0 && d3 <= 0);
  };
  for (let t = 0; t < idx.length / 3; t++) {
    const a = idx[t * 3], b = idx[t * 3 + 1], c0 = idx[t * 3 + 2];
    const ax = uv[a * 2], ay = uv[a * 2 + 1], bx = uv[b * 2], by = uv[b * 2 + 1];
    const cx = uv[c0 * 2], cy = uv[c0 * 2 + 1];
    if (Math.abs((bx - ax) * (cy - ay) - (by - ay) * (cx - ax)) < 1e-9) continue;  // 退化 UV 三角
    if (inside(ax, ay, bx, by, cx, cy)) return t;
  }
  return -1;
}
