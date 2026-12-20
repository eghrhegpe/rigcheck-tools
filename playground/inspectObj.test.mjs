import test from 'node:test';
import assert from 'node:assert/strict';
import {inspectObjText} from './inspectObj.mjs';

test('parses triangle and quad faces with 1-based indices', () => {
  const m = inspectObjText('v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nf 1 2 3 4\n');
  assert.equal(m.vertices, 4);
  assert.equal(m.tri, 2);
  assert.deepEqual([...m.parts[0].indices], [0, 1, 2, 0, 2, 3]);
  assert.equal(m.joints, 0);
});

test('supports negative indices within the face', () => {
  const m = inspectObjText('v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\nf -1 -2 -3\n');
  assert.equal(m.tri, 2);
  assert.deepEqual([...m.parts[0].indices], [0, 1, 2, 2, 1, 0]);
});

test('rejects empty or malformed OBJ', () => {
  assert.throws(() => inspectObjText('# only a comment\n'), /format/);
  assert.throws(() => inspectObjText('v 0 0 0\nf 1 2 3\n'), /format/);
  assert.throws(() => inspectObjText('v 0 0 0\nv 1 0 0\nv 0 1 0\nv 9 9 0\nf 1 2 99\n'), /format/);
});

test('accepts slashed face corners and counts vt/vn', () => {
  const src = 'v 0 0 0\r\nv 1 0 0\r\nv 0 1 0\r\nvt 0 0\r\nvt 1 0\r\nvt 0 1\r\nvn 0 0 1\r\n' +
    'f 1/1/1 2/2/1 3/3/1\r\nf 1/1 2/2 3/3\r\nf 1//1 2//1 3//1\r\n';
  const m = inspectObjText(src);
  assert.equal(m.tri, 3);
  assert.equal(m.uvs, 3);
  assert.equal(m.normals, 1);
  assert.deepEqual([...m.parts[0].indices], [0, 1, 2, 0, 1, 2, 0, 1, 2]);
});

test('counts vertex data lines even without faces using them', () => {
  const m = inspectObjText('v 0 0 0\nvt 0 0\nvt 1 0\nvn 0 0 1\nv 1 0 0\nv 0 1 0\nf 1 2 3\n');
  assert.equal(m.uvs, 2);
  assert.equal(m.normals, 1);
  assert.equal(m.tri, 1);
});

test('accepts tab-separated records and rejects non-integer face indices', () => {
  const m = inspectObjText('v\t0\t0\t0\nv\t1\t0\t0\nv\t0\t1\t0\nvt\t0\t0\nvn\t0\t0\t1\nf\t1/1/1\t2/1/1\t3/1/1\n');
  assert.equal(m.tri, 1);
  assert.equal(m.uvs, 1);
  assert.equal(m.normals, 1);
  assert.throws(() => inspectObjText('v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1.5 2 3\n'), /format/);
  assert.throws(() => inspectObjText('v 0 0 0\nv 1 0 0\nv 0 1 0\nvt\nf 1 2 3\n'), /format/);
  assert.throws(() => inspectObjText('v 0 0 0\nv 1 0 0\nv 0 1 0\nvn 0 1\nf 1 2 3\n'), /format/);
});

