import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import * as pool from './variant_pool.js';
import {createDataLoader} from './data_loader.js';

const app = readFileSync(new URL('../app.js', import.meta.url), 'utf8');
const exact = {name:'same.glb', dir:'asset/b/db', model_ref:'b/db/same.glb', registered:true};
const fallback = {...exact, dir:'asset/a/da', model_ref:'a/da/same.glb'};
// openVariant3D 的舞台闸门依赖：单测里按真实语义打桩（提交前摘隐、错误/回退释放暂扣）。
function stageGate(ctx) {
  ctx.scene = {};
  ctx.DATA = ctx.DATA ?? '';
  ctx._stageHold = null;
  ctx._stageState = () => ({state:'READY', asset_id:'asset', version_id:'new.glb', source_hash:null});
  ctx._stageStageRender = seq => {
    ctx._stageHold = seq;
    for (const o of [ctx.mesh, ctx.wire, ctx.edgeLines]) if (o) o.visible = false;
  };
  ctx._stageDropRender = () => { ctx._stageHold = null; };
  ctx._stageCommitRender = () => true;
  ctx._stageMove = () => true;
  ctx._stageShowPreview = () => true;
  ctx._stageHidePreview = () => {};
  ctx._variantCheapPreview = () => null;
  ctx.partmap = async () => ({variants: []});
  return ctx;
}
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
    mesh:null,wire:null,D:{},$:()=>({replaceChildren:noop}),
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
    D:{g1_evidence:{},g1_finding:{}},$:()=>null,window:{__viewerReady:true},cleared:false};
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

test('returning to an already selected strict 3D tab requests fresh verification', () => {
  const calls = [];
  const ctx = {_strictG1:{},curTab:'overview',vTab:'3d',
    showPane:t=>{ctx.curTab=t;calls.push(['pane',t]);},
    setVariantTab:t=>calls.push(['verify',t]),TABFN:{variant:()=>calls.push(['render'])}};
  const start=app.indexOf('function enterRailPane(');
  assert.ok(start>=0);
  runInNewContext(app.slice(start,app.indexOf('\n}',start)+2),ctx);
  ctx.enterRailPane('variant');
  assert.deepEqual(calls,[['pane','variant'],['verify','3d']]);
  ctx.enterRailPane('variant');
  assert.deepEqual(calls.slice(2),[['pane','variant'],['render']]);
  ctx._strictG1=null;
  ctx.curTab='overview';
  ctx.enterRailPane('variant');
  assert.deepEqual(calls.slice(4),[['pane','variant'],['render']]);
});

test('a late exact stage body that ignores abort cannot commit data', async t => {
  const oldFetch=globalThis.fetch;
  t.after(()=>{globalThis.fetch=oldFetch;});
  const url='/api/obj-three?dir=asset&obj=b%2Fdb%2Fsame.glb&exact=1';
  const extract=(name)=>{
    const start=app.search(new RegExp('^(?:async )?function '+name+'\\(', 'm'));
    assert.ok(start>=0);
    return app.slice(start,app.indexOf('\n}',start)+2);
  };
  for (const leave of [true,false]) {
    const events=[], noop=()=>{}, previous={data:'existing'};
    const ctx={AbortController,_strictG1:{},_previewSeq:1,_switchSeq:0,_dataCtrl:null,
      DATA:'prior-url',D:previous,curTab:'variant',curAsset:asset,metas:[],window:{__viewerReady:true},
      clearFindingHighlight:noop,clearPoseCandidate:noop,$:()=>({replaceChildren:noop}),vlog:noop,recomputeGate:noop,loadMappingGate:noop,
      renderStats:noop,renderSourcesHook:noop,emitState:noop,showPane:noop,console:{log:noop},
      applyData:()=>events.push('apply'),syncUrl:()=>events.push('url')};
    ctx.loadJson=createDataLoader({$:ctx.$,statsEmpty:()=>null,getToken:()=>ctx._switchSeq,
      getAsset:()=>ctx.curAsset,getMetas:()=>[],getD:()=>ctx.D,setD:v=>{ctx.D=v;},
      normalizeD:x=>x,emptyD:()=>({})});
    runInNewContext(['switchData','cancelStrictStageLoad'].map(extract).join('\n'),ctx);
    let reply,onBody,signal;
    const waiting=new Promise(resolve=>{onBody=resolve;});
    globalThis.fetch=async (u,opts)=>{
      assert.equal(u,url);
      signal=opts.signal;
      return {ok:true,json:()=>new Promise(resolve=>{reply=resolve;onBody();})};
    };
    const switching=ctx.switchData(url,{force:true});
    await waiting;
    if(leave){ctx.curTab='overview';ctx.cancelStrictStageLoad();}
    assert.equal(signal.aborted,leave);
    reply({vertices:49397,poses:[]});
    assert.equal(await switching,!leave);
    assert.equal(ctx.DATA,leave?'prior-url':url);
    if(leave) assert.equal(ctx.D,previous);
    else assert.equal(ctx.D.vertices,49397);
    assert.deepEqual(events,leave?[]:['apply','url']);
  }
});

test('switching variants clears the previous stage and readings before the new data arrives', () => {
  const noop = () => {}, summary = {}, elements = {v3dSummary: summary};
  let request;
  const ctx = stageGate({_strictG1:null, _previewSeq:0, curTab:'variant', vTab:'3d', curAsset:asset,
    quadOn:false, _vActiveObj:'old.glb', _vModeByStage:{variant:'home'}, vModeAllowed:()=>true,
    syncVariantFocus:noop, clearFindingHighlight:()=>{ctx.cleared=true;}, mesh:{visible:true},
    wire:{visible:true}, edgeLines:{visible:true}, _vPicked:'keep', D:{g1_finding:{},g1_evidence:{},load_error:null},
    $:id=>elements[id], esc:x=>x, stemOf:x=>x, toast:noop,
    switchData:async (...args)=>{ request=args; return new Promise(()=>{}); }});
  const start=app.indexOf('async function openVariant3D(');
  runInNewContext(app.slice(start,app.indexOf('\n}',start)+2),ctx);
  ctx.openVariant3D('new.glb', asset.dir);
  assert.equal(request[0].includes('obj=new.glb'),true);
  assert.equal(ctx.mesh.visible,false);
  assert.equal(ctx.wire.visible,false);
  assert.equal(ctx.edgeLines.visible,false);
  assert.equal(ctx.cleared,true);
  assert.equal(ctx._vPicked,null);
  assert.equal(ctx.D.g1_finding,undefined);
  assert.match(summary.innerHTML,/new\.glb/);
  assert.match(summary.innerHTML,/正在加载新版读数/);
});

test('re-clicking the already loaded variant keeps the stage instead of clearing it', async () => {
  const noop = () => {}, summary = {innerHTML:'<b>new.glb</b><br>读数：obj_three'};
  const elements = {v3dSummary: summary};
  let request;
  const ctx = stageGate({_strictG1:null, _previewSeq:0, curTab:'variant', vTab:'3d', curAsset:asset,
    quadOn:false, _vActiveObj:'new.glb', _vModeByStage:{variant:'home'}, vModeAllowed:()=>true,
    syncVariantFocus:noop, clearFindingHighlight:()=>{ctx.cleared=true;}, mesh:{visible:true, parent:null},
    wire:{visible:true}, edgeLines:{visible:true}, _vPicked:'keep',
    DATA:'/api/obj-three?dir=asset&obj=new.glb', D:{load_error:null}, $:id=>elements[id],
    esc:x=>x, stemOf:x=>x, toast:noop, borrow3DToVariant:()=>false,
    switchData:async (...args)=>{ request=args; return true; }});
  ctx.mesh.parent = ctx.scene;
  const start=app.indexOf('async function openVariant3D(');
  runInNewContext(app.slice(start,app.indexOf('\n}',start)+2),ctx);
  await ctx.openVariant3D('new.glb', asset.dir);
  assert.equal(request[0],'/api/obj-three?dir=asset&obj=new.glb');
  assert.equal(ctx.mesh.visible,true);
  assert.equal(ctx.wire.visible,true);
  assert.equal(ctx.edgeLines.visible,true);
  assert.equal(ctx.cleared,undefined);
  assert.equal(ctx._vPicked,'keep');
  assert.match(summary.innerHTML,/读数：obj_three/);
});

test('failed exact stage offers a fresh same-version check, never a model switch', async () => {
  const start = app.indexOf('async function openVariant3D(');
  for (const strict of [true, false]) {
    const retries = [], noop = () => {}, summary = {}, button = {}, banner = {}, message = {};
    const elements = {v3dSummary:summary, evidenceRefNotice:banner,
      evidenceRefMessage:message, evidenceRefRetry:button};
    let request;
    const ctx = stageGate({_strictG1:strict ? {asset:'asset', id:'match'} : null,
      _previewSeq:0, curTab:'variant', vTab:'3d', curAsset:asset, quadOn:false, _vActiveObj:null,
      _vModeByStage:{variant:'home'}, vModeAllowed:()=>true, syncVariantFocus:noop,
      clearFindingHighlight:noop,
      switchData:async (...args)=>{ request = args; return true; },
      D:{load_error:'HTTP 503'}, mesh:{visible:true}, wire:{visible:true}, edgeLines:null, $:id=>elements[id],
      esc:x=>x, stemOf:x=>x, toast:noop,
      setVariantTab:t=>retries.push(t)});
    const noticeStart=app.indexOf('function evidenceRefNotice(');
    runInNewContext(app.slice(noticeStart,app.indexOf('\n}',noticeStart)+2) + '\n'
      + app.slice(start,app.indexOf('\n}',start)+2),ctx);
    await ctx.openVariant3D(exact.name,asset.dir,strict ? {model:exact.model_ref,
      report:{evidence_ref_id:'match'}} : null);
    assert.equal(ctx.mesh.visible,false);
    assert.equal(ctx.wire.visible,false);
    assert.match(summary.innerHTML,/HTTP 503/);
    assert.equal(request[0].endsWith('&exact=1'),strict);
    if (strict) {
      assert.match(message.textContent,/加载失败.*不会换版/);
      assert.equal(button.hidden,false);
      button.onclick();
      assert.equal(button.disabled,true);
      ctx.curTab='overview';
      button.onclick();
      assert.deepEqual(retries,['3d']);
      ctx.evidenceRefNotice('正在核验');
      assert.equal(button.hidden,true);
      assert.equal(button.onclick,null);
    } else {
      assert.match(summary.innerHTML,/重选同一版/);
      assert.equal(button.onclick,undefined);
      assert.equal(message.textContent,undefined);
    }
  }
});

test('G1 action reveals only a successfully displayed highlight on the still-current verified stage', async () => {
  const card = {hidden: true, replaceChildren() {}}, finding = {where: {faces: [1, 6]}, evidence: []};
  const attrs = new Map(), action = {dataset: {}, setAttribute: (k, v) => attrs.set(k, v)};
  let current = true, shown, toggles = 0, reveals = 0;
  const modelD = {};
  const ctx = {
    $: () => card, D: modelD, triIdx: [0, 1, 2],
    resolveG1Stage: async () => ({ok: true, finding}),
    evidenceRefNotice() {}, g1CardView: () => ({ui: {action: '定位'}, readout: {}, metrics: {}}),
    stemOf: x => x, document: {createElement: () => action}, renderEvidenceCard() {},
    toggleFindingHighlight: () => { toggles++; return shown; },
    viewport: {revealVariantViewport: () => { reveals++; }},
  };
  const start = app.indexOf('async function loadG1EvidenceCard(');
  runInNewContext(app.slice(start, app.indexOf('\n}', start) + 2), ctx);
  await ctx.loadG1EvidenceCard('fixture', 'asset', modelD, () => current, {report: {}});
  action.onclick(); // failed construction or toggle-off never scrolls
  assert.equal(attrs.get('aria-pressed'), 'false');
  assert.equal(reveals, 0);
  shown = true;
  action.onclick();
  assert.equal(attrs.get('aria-pressed'), 'true');
  assert.equal(reveals, 1);
  current = false;
  action.onclick();
  assert.equal(toggles, 2);
  assert.equal(reveals, 1);
});

test('ordinary slow A never commits before or over fast B, even when A ignores abort', async t => {
  const oldFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = oldFetch; });
  const waiting = new Map(), events = [], noop = () => {};
  globalThis.fetch = async (url, {signal}) => new Promise(resolve => {
    waiting.set(url, {signal, reply: data => resolve({ok: true, json: async () => data})});
  });
  const prior = {name: 'previous'}, next = {name: 'B'};
  const ctx = {
    AbortController, _switchSeq: 0, _dataCtrl: null, D: prior, DATA: '/previous.json', curTab: 'defect',
    curAsset: {dir: 'asset'}, clearPoseCandidate: noop, showPane: noop, vlog: noop, recomputeGate: noop,
    loadMappingGate: noop, renderSourcesHook: noop, emitState: noop, console: {log: noop},
    applyData: () => events.push(['render', ctx.D.name, ctx.DATA]),
    renderStats: () => events.push(['stats', ctx.D.name]),
    syncUrl: () => events.push(['url', ctx.DATA]),
  };
  ctx.loadJson = createDataLoader({
    $: () => ({}), statsEmpty: () => null, getToken: () => ctx._switchSeq,
    getAsset: () => ctx.curAsset, getMetas: () => [], getD: () => ctx.D,
    setD: value => { events.push(['data', value.name]); ctx.D = value; },
    normalizeD: x => x, emptyD: () => ({}),
  });
  const start = app.indexOf('async function switchData(');
  runInNewContext(app.slice(start, app.indexOf('\n}', start) + 2), ctx);
  const a = ctx.switchData('/A.json');
  const b = ctx.switchData('/B.json');
  assert.equal(ctx.D, prior);
  assert.equal(ctx.DATA, '/previous.json');
  assert.deepEqual(events, []);
  assert.equal(waiting.get('/A.json').signal.aborted, true);
  assert.equal(waiting.get('/B.json').signal.aborted, false);
  waiting.get('/B.json').reply(next);
  assert.equal(await b, true);
  waiting.get('/A.json').reply({name: 'A'});
  assert.equal(await a, false);
  assert.equal(ctx.D, next);
  assert.equal(ctx.DATA, '/B.json');
  assert.deepEqual(events, [['data', 'B'], ['render', 'B', '/B.json'], ['stats', 'B'], ['url', '/B.json']]);
});

test('cheap preview only accepts files within byte and pixel budgets', () => {
  const c0 = app.indexOf('const _PREVIEW_MAX_BYTES');
  const c1 = app.indexOf('const _stageObjects', c0);
  const f0 = app.indexOf('function _variantCheapPreview');
  const f1 = app.indexOf('\n}', f0) + 2;
  assert.ok(c0 >= 0 && c1 > c0 && f0 >= 0 && f1 > f0);
  const ctx = {stemOf: x => String(x).split('/').pop().replace(/\.[^.]+$/, '')};
  runInNewContext(app.slice(c0, c1) + '\n' + app.slice(f0, f1), ctx);
  const row = {in: 'dir/v.obj', preview: '/p.png', preview_bytes: 1024, preview_w: 640, preview_h: 480};
  const gen = {name: 'dir/v.obj', model_ref: 'dir/v.obj', preview_url: '/api/mesh-preview?x'};
  const pick = p => ctx._variantCheapPreview({pngs: [p]}, 'v.obj');
  assert.equal(pick(row), '/p.png');
  assert.equal(pick({...row, preview_bytes: 4 * 1024 * 1024 + 1}), null);
  assert.equal(pick({...row, preview_w: 5000, preview_h: 4000}), null);
  assert.equal(pick({...row, preview: null}), null);
  assert.equal(ctx._variantCheapPreview({pngs: [row]}, 'other.obj'), null);
  assert.equal(ctx._variantCheapPreview({pngs: [], variants: [gen]}, 'v.obj'), '/api/mesh-preview?x');
  assert.equal(ctx._variantCheapPreview({pngs: [{...row, preview_bytes: 9e9}], variants: [gen]}, 'v.obj'),
    '/api/mesh-preview?x');
});
