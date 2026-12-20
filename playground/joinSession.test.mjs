import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {runInNewContext} from 'node:vm';

const app=fs.readFileSync(new URL('./app.mjs',import.meta.url),'utf8');
const isolate=(name,ctx={})=>{
  const start=app.indexOf('function '+name+'(');
  assert.ok(start>=0,name+' must be used by the app');
  runInNewContext(app.slice(start,app.indexOf('\n}',start)+2),ctx);
  return ctx[name];
};

test('rigid comparison and fallback disarm an accepted edit without running a solver',()=>{
  const select=isolate('selectJoinPreview');
  const accepted={accepted:true,updates:[{face:0}]},seen=[];
  let applied=accepted;
  const run=mode=>select(mode,()=>seen.push('paint '+mode),
    ()=>(seen.push('trial '+mode),accepted),(trial)=>{applied=trial;});
  run('rigid');
  assert.equal(applied,null);
  assert.deepEqual(seen,['paint rigid']);
  run('snap');
  assert.equal(applied,accepted);
  assert.deepEqual(seen,['paint rigid','paint snap','trial snap']);
});

test('undo is bound to the current working session, not the UV panel',()=>{
  const model={uvScales:{islandStats:new Set([1,2])}}, edits={model:{},undo:[model]}, seen=[];
  const prev=isolate('undoPreviewJoin',{view:{},loadJoinPreview:(session,next,feedback)=>{
    seen.push(feedback);session.model=next;
  }});
  assert.equal(prev(edits),true);
  assert.equal(edits.model,model);
  assert.deepEqual(seen,['previewUndone']);
  assert.equal(edits.undo.length,0);
  assert.equal(prev({}),false);
});
