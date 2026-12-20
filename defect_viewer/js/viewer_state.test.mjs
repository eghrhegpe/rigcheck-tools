import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import { createHomePane } from './home.js';

function home(stat, asset = null) {
  const nodes = new Map();
  const $ = id => {
    if (!nodes.has(id)) nodes.set(id, {});
    return nodes.get(id);
  };
  createHomePane({ $, getTab: () => 'overview', getStatus: () => stat, getAsset: () => asset, getOutfit: () => '私服',
    matchAssetDefect: () => ({meta: {}, how: 'exact'}), assetVisual: () => '', assetBudgetHtml: () => '' })();
  return $('homeBody').innerHTML;
}
test('offline, booting, empty and ready have distinct actions', () => {
  assert.match(home(null), /无法读取资产库/);
  assert.match(home({assets: [], status_boot: true}), /正在生成/);
  assert.match(home({assets: []}), /资产库为空/);
  assert.match(home({assets: [{}]}), /还没有选择资产/);
});
test('foreign stale metrics are collapsed and attributed before display', () => {
  const html = home({}, {dir:'样本', outfits:[{name:'和服'}], files:{glb:{
    path:'rigcheck-dist/样本/和服/model.glb', stale:'content_changed'}}});
  assert.match(html, /切换到和服/);
  assert.match(html, /<details[^>]*>\s*<summary>[^<]*和服[^<]*过期/);
  assert.doesNotMatch(html, /指针件精确匹配/);
});

test('unregistered outfit links to sources instead of a dead switch', () => {
  const html = home({}, {dir:'样本', outfits:[{name:'私服'}], files:{glb:{path:'样本/和服/x.glb'}}});
  assert.match(html, /查看数据源/);
  assert.doesNotMatch(html, /切换到和服/);
});

// Drive the actual async handler with a deferred model response, without WebGL.
test('leaving compare before model response cannot reclaim viewport', async () => {
  const src = readFileSync(new URL('../app.js', import.meta.url), 'utf8');
  const code = src.slice(src.indexOf('function exitQuad()'), src.indexOf('function snapshot()'));
  const pending = Promise.withResolvers();
  const button = {};
  let commits = 0;
  const ctx = vm.createContext({quadOn:false, curTab:'variant', vTab:'quad', curAsset:{dir:'A'},
    curGen:'G', curOutfit:'O', _quadSeq:0, _vGateState:{quad:true}, $:()=>button,
    partmap:async()=>({}), variantPool:()=>({playable:[{name:'a'},{name:'b'}]}),
    toast:()=>{}, vlog:()=>{}, cachedJson:()=>pending.promise, disposeQuad:()=>{commits++;}});
  vm.runInContext(code,ctx);
  const job = ctx.toggleQuad();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(button.disabled,true);
  ctx.curTab = 'uv';
  ctx.exitQuad();
  pending.resolve({});
  await job;
  assert.equal(commits,0);
  assert.equal(button.disabled,false);
});
