import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import * as pool from './variant_pool.js';

const app = readFileSync(new URL('../app.js', import.meta.url), 'utf8');
const exact = {name:'same.glb', dir:'asset/b/db', model_ref:'b/db/same.glb', registered:true};
const fallback = {...exact, dir:'asset/a/da', model_ref:'a/da/same.glb'};
const asset = {dir:'asset', outfits:[{name:'a'},{name:'b'}],
  generations:[{name:'a·da', outfit:'a', dir:fallback.dir},{name:'b·db',outfit:'b',dir:exact.dir}]};
function setup(variants=[fallback,exact], strict=true) {
  const events = [], noop = () => {};
  const ref = {asset:'asset',model:exact.model_ref,id:'match'};
  const ctx = {...pool, URLSearchParams, curAsset:asset, curOutfit:'a',curGen:'a·da',
    curTab:'variant',vTab:'3d',quadOn:false,_previewSeq:0,_strictG1:strict?ref:null,
    partmap:async()=>({variants}),takeDeepObj:()=>'', evidenceRefNotice:s=>events.push(['notice',s]),
    renderDimPicker:noop,renderPageHeader:noop,renderSourcesHook:noop,renderVariant:noop,renderV3dPick:noop,
    renderVariantGrid:noop,emitStateHook:noop,syncVariantFocus:noop,clearFindingHighlight:noop,
    mesh:null,wire:null,D:{},$:()=>({}),
    fetchJson:async url=>{events.push(['proof',url]);return {ok:true,evidence_ref_id:'match'};},
    openVariant3D:async (name,dir,v)=>events.push(['stage',name,dir,v?.model])};
  const start=app.indexOf('async function ensureVariant3D(');
  assert.ok(start>=0);
  runInNewContext(app.slice(start,app.indexOf('\n}',start)+2),ctx);
  return {ctx, events};
}

test('strict source uses the full registered model and aligns the nondefault scope', async () => {
  const {ctx,events}=setup();
  await ctx.ensureVariant3D();
  assert.equal(ctx.curOutfit,'b');
  assert.equal(ctx.curGen,'b·db');
  const req=events.filter(x=>x[0]==='proof'||x[0]==='stage');
  assert.equal(req.length,2);
  assert.equal(new URL(req[0][1],'http://localhost').searchParams.get('obj'),exact.model_ref);
  assert.deepEqual(req[1],['stage','same.glb','asset',exact.model_ref]);
});

test('strict source missing, duplicate, unregistered or rejected never falls back', async () => {
  for(const rows of [[fallback],[fallback,exact,{...exact,registered:false}],
                    [fallback,{...exact,registered:false}],[fallback,exact]]) {
    const {ctx,events}=setup(rows);
    ctx.fetchJson=async()=>({ok:true,evidence_ref_id:'different'});
    await ctx.ensureVariant3D();
    assert.equal(ctx.curGen,'a·da');
    assert.ok(events.some(x=>x[0]==='notice'));
    assert.ok(!events.some(x=>x[0]==='stage'));
  }
});

test('proof returning after leaving the stage cannot change the scope or load a model', async () => {
  const {ctx,events}=setup();
  let reply, started;
  const entered = new Promise(resolve=>{started=resolve;});
  ctx.fetchJson=()=>new Promise(resolve=>{reply=resolve;started();});
  const p=ctx.ensureVariant3D();
  await entered;
  ctx.vTab='parts';
  reply({ok:true,evidence_ref_id:'match'});
  await p;
  assert.equal(ctx.curGen,'a·da');
  assert.ok(!events.some(x=>x[0]==='stage'));
});

test('ordinary stage still selects its scoped default', async () => {
  const {ctx,events}=setup([fallback,exact],false);
  await ctx.ensureVariant3D();
  assert.deepEqual(events,[['stage','same.glb','asset',undefined]]);
  assert.equal(ctx.curGen,'a·da');
});

test('owned directory comparison supports Windows slashes without suffix matching', () => {
  const model = {...exact,dir:'asset\\b\\db'};
  assert.equal(pool.strictVariantTarget({variants:[model]},asset,
    {asset:asset.dir,model:model.model_ref}).gen,'b·db');
  assert.deepEqual(pool.variantPool({variants:[model]},exact.dir).playable,[model]);
  assert.equal(pool.strictVariantTarget({variants:[{...model,dir:'other/b/db'}]},asset,
    {asset:asset.dir,model:model.model_ref}).unresolvedScope,true);
});


test('leaving a strict stage aborts data and clears the previous locator', () => {
  const control = new AbortController();
  const ctx = {_strictG1:{},_previewSeq:4,_switchSeq:6,_dataCtrl:control,
    D:{g1_evidence:{},g1_finding:{}},window:{__viewerReady:true},cleared:false};
  ctx.clearFindingHighlight=()=>{ctx.cleared=true;};
  const start=app.indexOf('function cancelStrictStageLoad(');
  runInNewContext(app.slice(start,app.indexOf('\n}',start)+2),ctx);
  ctx.cancelStrictStageLoad();
  assert.equal(control.signal.aborted,true);
  assert.equal(ctx._previewSeq,5);
  assert.equal(ctx._switchSeq,7);
  assert.deepEqual(ctx.D,{});
  assert.equal(ctx.cleared,true);
});
