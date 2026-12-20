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

