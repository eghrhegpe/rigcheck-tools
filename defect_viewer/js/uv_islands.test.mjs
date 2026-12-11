import test from 'node:test';
import assert from 'node:assert/strict';
import { computeUvIslands, hitUvTriangle } from './uv_islands.js';

const quad = {
  positions: [0, 0, 0, 1, 0, 0, 0, 1, 0, 1, 1, 0],
  uvs: [0, 0, 1, 0, 0, 1, 1, 1],
  indices: [0, 1, 2, 2, 1, 3],
};

test('共享 UV 边的两个三角属于同一岛', () => {
  const r = computeUvIslands(quad);
  assert.equal(r.count, 1);
  assert.deepEqual([...r.tri], [0, 0]);
});

test('UV 相同但 3D 位置不同，不能并岛', () => {
  const r = computeUvIslands({
    positions: [0, 0, 0, 1, 0, 0, 0, 1, 0, 10, 0, 0, 11, 0, 0, 10, 1, 0],
    uvs: [0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1],
    indices: [0, 1, 2, 3, 4, 5],
  });
  assert.equal(r.count, 2);
});

test('只共享一个 UV 顶点（不共享边）的两个三角，按 glb_uv_peek 口径也属于同一岛', () => {
  const r = computeUvIslands({
    positions: [0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 1, 0, 1, 1, 0, -1, 1, 0],
    uvs: [0, 0, 1, 0, 0, 1, 0, 1, 1, 1, -1, 1],
    indices: [0, 1, 2, 2, 3, 4],
  });
  assert.equal(r.count, 1);
  assert.deepEqual([...r.tri], [0, 0]);
});

test('完全不共享 UV 顶点的两个三角仍是两个岛', () => {
  const r = computeUvIslands({
    positions: [0, 0, 0, 1, 0, 0, 0, 1, 0, 10, 0, 0, 11, 0, 0, 10, 1, 0],
    uvs: [0, 0, 1, 0, 0, 1, 10, 0, 11, 0, 10, 1],
    indices: [0, 1, 2, 3, 4, 5],
  });
  assert.equal(r.count, 2);
});

test('2D 拾取跳过退化 UV 三角并命中普通三角', () => {
  assert.equal(hitUvTriangle({ uvs: [0, 0, 1, 0, 0, 1], indices: [0, 1, 2] }, 0.2, 0.2), 0);
  assert.equal(hitUvTriangle({ uvs: [0, 1, 0, 1, 0, 1], indices: [0, 1, 2] }, 0.5, 0.5), -1);
});
