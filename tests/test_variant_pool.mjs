// 变体池筛选回归：卡片、chip、3D 首版、四模必须同源。
import { variantPool } from '../defect_viewer/js/variant_pool.js';
import assert from 'node:assert';

const pm = { variants: [
  { name: '私服/和服1.obj', dir: '私服·tripo', registered: true,  broken: false, format: 'obj' },
  { name: '私服/和服2.obj', dir: '私服·tripo', registered: true,  broken: false, format: 'obj' },
  { name: '私服/坏.obj',   dir: '私服·tripo', registered: true,  broken: true,  format: 'obj' },
  { name: '私服/混元.obj', dir: '私服·混元',  registered: true,  broken: false, format: 'obj' },
  { name: '制服/校服.glb', dir: '制服·tripo', registered: true,  broken: false, format: 'glb' },
  { name: '私服/未登记.obj', dir: '私服·tripo', registered: false, broken: false, format: 'obj' },
] };

const tripo = variantPool(pm, '私服·tripo');
assert.equal(tripo.scoped.length, 4);
assert.equal(tripo.playable.length, 2); // broken 和未登记都不进 3D 池
assert.equal(tripo.allPlayable.length, 4);
assert.equal(tripo.all.length, 6);

const objOnly = variantPool(pm, null, { objOnly: true });
assert.equal(objOnly.healthy.length, 4); // glb 被排除，broken 被排除，未登记仍保留
assert.equal(objOnly.playable.length, 3);

const outfit = variantPool(pm, '私服·tripo', { outfit: '私服' });
assert.equal(outfit.scoped.length, 4); // 本服装有归属件才收窄
assert.equal(outfit.playable.length, 2);

const fallback = variantPool(pm, '制服·tripo', { outfit: '私服' });
assert.equal(fallback.scoped.length, 1); // 当前源没有私服件，保留源内全部，便于回退展示

console.log('ok');
