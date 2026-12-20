import {selfIntersectionStats} from './inspectSelfint.mjs';
// OBJ → 与 inspect() 相同的模型结构：单 part、无蒙皮、faces 展开为三角。
// OBJ 面号是 1-based 且可为负（相对当前顶点表尾）；n-gon 扇形三角化。
// 面角支持 v、v/vt、v//vn、v/vt/vn；vt 用于 UV 结构检查，vn 只计数。
import {maxBytes} from './inspect.mjs';
import {topologyStats, createUvAnalyzer, UV_DEGENERATE_WARN, MAX_UV_OVERLAP,
  markCrossings, VERT_WARN} from './inspectMesh.mjs';

function check(ok, code = 'format') { if (!ok) throw Error(code); }

export function inspectObjText(text) {
  check(text.length <= maxBytes, 'size');
  const positions = [], corners = [], uvCorners = [], vtCoords = [];
  let seen = 0, vtCount = 0, vnCount = 0;
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith('#')) continue;
    const [head, ...f] = line.split(/\s+/);
    if (head === 'v') {
      check(f.length >= 3);
      const x = +f[0], y = +f[1], z = +f[2];
      check(Number.isFinite(x) && Number.isFinite(y) && Number.isFinite(z));
      positions.push(x, y, z);
      seen = positions.length / 3;
    } else if (head === 'vt') {
      check(f.length >= 1 && Number.isFinite(+f[0]));
      const u = +f[0], v = f.length >= 2 ? +f[1] : 0;
      check(Number.isFinite(u) && Number.isFinite(v));
      vtCoords.push(u, v);
      vtCount++;
    } else if (head === 'vn') {
      check(f.length >= 3 && f.slice(0, 3).every(v => Number.isFinite(+v)));
      vnCount++;
    } else if (head === 'f') {
      const idx = [], tidx = [];
      for (const tok of f) {
        const parts = tok.split('/');
        const n = Number(parts[0]);
        check(Number.isInteger(n) && n !== 0, 'format');
        idx.push(n > 0 ? n - 1 : seen + n);
        let t = -1;
        if (parts.length >= 2 && parts[1] !== '') {
          const k = Number(parts[1]);
          check(Number.isInteger(k) && k !== 0, 'format');
          t = k > 0 ? k - 1 : vtCoords.length / 2 + k;
          check(t >= 0, 'format');
        }
        tidx.push(t);
      }
      check(idx.length >= 3, 'format');
      for (let i = 1; i + 1 < idx.length; i++) {
        corners.push(idx[0], idx[i], idx[i + 1]);
        uvCorners.push(tidx[0], tidx[i], tidx[i + 1]);
      }
    }
  }
  check(positions.length >= 9 && corners.length >= 3, 'format');
  const count = positions.length / 3;
  check(!corners.some(i => i < 0 || i >= count), 'format');
  check(!uvCorners.some(t => t >= vtCoords.length / 2), 'format');
  const position = Float32Array.from(positions);
  const indices = Uint32Array.from(corners);
  const parts = [{mesh:0, position, indices, base:0}];
  const topology = topologyStats(parts);
  const uvAnalyzer = createUvAnalyzer({maxOverlap:MAX_UV_OVERLAP});
  for (let t = 0; t < indices.length / 3; t++) {
    const ta = uvCorners[t*3], tb = uvCorners[t*3+1], tc = uvCorners[t*3+2];
    if (ta < 0 || tb < 0 || tc < 0) continue;
    const a = indices[t*3], b = indices[t*3+1], c = indices[t*3+2];
    uvAnalyzer.add(
      vtCoords[ta*2], vtCoords[ta*2+1], vtCoords[tb*2], vtCoords[tb*2+1],
      vtCoords[tc*2], vtCoords[tc*2+1],
      position[a*3], position[a*3+1], position[a*3+2],
      position[b*3], position[b*3+1], position[b*3+2],
      position[c*3], position[c*3+1], position[c*3+2], 0, {id:t, verts:[a,b,c]});
  }
  const uv = uvAnalyzer.finish(indices.length / 3);
  const findings = [];
  const warn = (code, extra = {}) => findings.push({code, level:'WARN', ...extra});
  if (topology.degenerate)
    warn('DEGENERATE_FACES', {where:{count:topology.degenerate, verts:topology.degenerateVerts}});
  if (topology.nonmanifoldEdges)
    warn('NONMANIFOLD_EDGES', {where:{count:topology.nonmanifoldEdges, verts:topology.nonmanifoldVerts}});
  if (!uv.triangles) findings.push({code:'UV_ABSENT', level:'INFO'});
  else {
    if (uv.degenerate && uv.degenerateRatio > UV_DEGENERATE_WARN)
      warn('UV_DEGENERATE', {where:{count:uv.degenerate}});
    if (uv.overlap?.verdict === 'OVERLAP')
      warn('UV_OVERLAP', {pct:uv.overlap.areaFrac * 100, where:{tris:uv.overlap.overlappedTris}});
    const q = uv.quality;
    if (q?.outCanvas) warn('UV_OUT_OF_CANVAS', {where:{count:q.outCanvas}});
    if (q?.needle) {
      const major = q.areaFrac.needle > 0.001 || q.needle > 100;
      findings.push({code:'UV_NEEDLE', level:major ? 'WARN' : 'INFO', where:{count:q.needle}});
    }
    if (q?.distorted && q.areaFrac.distorted > 0.001) {
      const major = q.areaFrac.distorted > 0.01;
      findings.push({code:'UV_DISTORTED', level:major ? 'WARN' : 'INFO',
        pct:q.areaFrac.distorted * 100, where:{count:q.distorted}});
    }
    if (q?.flipped) findings.push({code:'UV_FLIPPED', level:'INFO', where:{count:q.flipped}});
  }
  if (count > VERT_WARN) findings.push({code:'VERT_BUDGET', level:'INFO', where:{count}});
  const selfIntersection = selfIntersectionStats(parts);
  markCrossings(uvAnalyzer, selfIntersection.samples);
  if (selfIntersection.pairs) findings.push({code:'SELFINT_CROSSING',level:'INFO',where:{count:selfIntersection.pairs}});
  const uvLayers = [{material:0, uv:Float32Array.from(vtCoords), indices:Int32Array.from(uvCorners),
    faceIds:Array.from({length:indices.length/3},(_,i)=>i)}];
  parts[0].uvLayer = uvLayers[0];
  return {uvLayers, uvScales:uvAnalyzer.scales, uvHeat:uvAnalyzer.heat, uvSamples:uvAnalyzer.samples, selfIntersection, parts, nodes:[{}], vertices:count, tri:indices.length / 3, joints:0,
    findings, weighted:0, shares:[], multiple:false, unindexed:false,
    uvs:vtCount, normals:vnCount, topology, uv};
}
