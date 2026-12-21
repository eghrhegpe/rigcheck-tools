import test from 'node:test';
import assert from 'node:assert/strict';
import { createDataLoader } from './data_loader.js';

test('a delayed candidate cannot update another asset without a new data request', async () => {
  let resolve;
  const previousFetch = globalThis.fetch;
  globalThis.fetch = () => new Promise(r => { resolve = r; });
  let active = true, writes = 0;
  const stats = {textContent: 'original'};
  const load = createDataLoader({
    $: () => stats, statsEmpty: () => null, getToken: () => 1,
    getAsset: () => ({}), getMetas: () => [], normalizeD: d => d,
    getD: () => ({}), emptyD: () => ({}), setD: () => { writes++; },
  });
  try {
    const pending = load('/fixture-delayed.json', 1, null, {current: () => active, accept: () => true});
    active = false;
    resolve(new Response(JSON.stringify({poses: []})));
    assert.equal(await pending, false);
    assert.equal(writes, 0);
    assert.equal(stats.textContent, 'original');
  } finally { globalThis.fetch = previousFetch; }
});

test('unmatched candidate reads leave the loaded report and stats intact', async () => {
  const previousFetch = globalThis.fetch;
  globalThis.fetch = async () => new Response(JSON.stringify({poses: []}));
  const stats = {textContent: 'original'};
  let writes = 0;
  const load = createDataLoader({
    $: () => stats, statsEmpty: () => null, getToken: () => 1,
    normalizeD: d => d, setD: () => { writes++; },
  });
  try {
    assert.equal(await load('/fixture-unmatched.json', 1, null, {accept: () => false}), false);
    assert.equal(writes, 0);
    assert.equal(stats.textContent, 'original');
  } finally { globalThis.fetch = previousFetch; }
});
