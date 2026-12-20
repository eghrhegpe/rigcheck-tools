import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {inspectObjText} from './inspectObj.mjs';
import {joinCategory,adaptiveJoin,joinRisk,joinTrial,joinBenefit,rigidRotationDeg,compareJoinCandidates,runJoinPlan,runJoinLoop,JOIN_STRATEGIES,compareJoins,seamChains,seamAlignment,uvBoundaries, boundarySelection, segmentDistance, partitionIslandCorners, filterIslands, islandRows, rankIslands, rampPosition, faceScale, uvProjection, topologyStats, createUvAnalyzer, overlapArea, clipArea, islandScaleOverlay} from './inspectMesh.mjs';

test('topology counts boundary, non-manifold edges and degenerate faces', () => {
  const quad = {
    position: Float32Array.from([0,0,0, 1,0,0, 1,1,0, 0,1,0]),
    indices: Uint32Array.from([0,1,2, 0,2,3]),
  };
  const q = topologyStats([quad]);
  assert.equal(q.triangles, 2);
  assert.equal(q.boundaryEdges, 4);
  assert.equal(q.nonmanifoldEdges, 0);
  assert.equal(q.degenerate, 0);

  const fan = {
    position: Float32Array.from([0,0,0, 1,0,0, 0,1,0, 0,-1,0, 0,0,1]),
    indices: Uint32Array.from([0,1,2, 0,1,3, 0,1,4]),
  };
  const f = topologyStats([fan]);
  assert.equal(f.nonmanifoldEdges, 1);
  assert.deepEqual([...f.nonmanifoldVerts].sort((a,b)=>a-b), [0,1]);

  const flat = {
    position: Float32Array.from([0,0,0, 1,0,0, 2,0,0, 3,3,3]),
    indices: Uint32Array.from([0,1,2, 0,0,3]),
  };
  const d = topologyStats([flat]);
  assert.equal(d.degenerate, 2);
  assert.ok(d.degenerateVerts.includes(0));
  assert.ok(d.degenerateVerts.includes(1));
  assert.ok(d.degenerateVerts.includes(2));
});

test('topology merges welded edges across primitives like part_peek', () => {
  const left = {
    position: Float32Array.from([0,0,0, 1,0,0, 0,1,0]),
    indices: Uint32Array.from([0,1,2]),
  };
  const right = {
    position: Float32Array.from([1,0,0, 0,1,0, 1,1,0]),
    indices: Uint32Array.from([0,1,2]),
  };
  const seam = topologyStats([left, right]);
  assert.equal(seam.triangles, 2);
  assert.equal(seam.boundaryEdges, 4);
  assert.equal(seam.nonmanifoldEdges, 0);
});

const T = (...pts) => pts.flat();
test('UV overlap primitives match the uv_overlap selftest contract', () => {
  const t1 = T([0,0],[1,0],[0,1]);
  const cases = [
    ['same', T([0,0],[1,0],[0,1]), true, 0.5],
    ['half_over', T([0.5,-0.5],[1.5,-0.5],[0.5,0.5]), true, 0.125],
    ['vertex_touch', T([1,0],[2,0],[1,1]), false, 0],
    ['edge_opp', T([0,0],[1,0],[1,-1]), false, 0],
    ['edge_same', T([0,0],[1,0],[1,1]), true, 0.25],
    ['dust_strip', T([0,0],[0.5,3e-6],[0,3e-6]), null, null],
    ['apart', T([2,2],[3,2],[2,3]), false, 0],
    ['mirror', T([0,1],[1,0],[0,0]), true, 0.5],
  ];
  for (const [name, t2, wantBool, wantArea] of cases) {
    const hit = overlapArea(t1, t2), area = clipArea(t1, t2);
    if (wantBool === null) {
      assert.ok(!(hit && area >= 1e-6), name + ' dust must not count');
    } else {
      assert.equal(hit, wantBool, name + ' bool');
      assert.ok(Math.abs(area - wantArea) < 1e-9, name + ' area ' + area);
    }
  }
});

test('UV analyzer counts islands, degenerate faces and same-material overlaps', () => {
  // Two adjacent triangles sharing a UV edge and world edge: one island, no overlap.
  const a = createUvAnalyzer();
  a.add(0,0, 1,0, 0,1, 0,0,0, 1,0,0, 0,1,0, 0);
  a.add(1,0, 1,1, 0,1, 1,0,0, 1,1,0, 0,1,0, 0);
  const adj = a.finish();
  assert.equal(adj.present, true);
  assert.equal(adj.triangles, 2);
  assert.equal(adj.islands, 1);
  assert.equal(adj.degenerate, 0);
  assert.equal(adj.overlap.pairs, 0);
  assert.equal(adj.overlap.verdict, 'NO_OVERLAP');

  // Same UV triangle at different world positions, same material: overlap.
  const b = createUvAnalyzer();
  b.add(0,0, 1,0, 0,1, 0,0,0, 1,0,0, 0,1,0, 0);
  b.add(0,0, 1,0, 0,1, 5,0,0, 6,0,0, 5,1,0, 0);
  const rep = b.finish();
  assert.equal(rep.overlap.pairs, 1);
  assert.equal(rep.overlap.overlappedTris, 2);
  assert.ok(rep.overlap.areaFrac > 0.99);
  assert.equal(rep.overlap.verdict, 'OVERLAP');

  // Same overlap across different materials is allowed (separate UV spaces).
  const c = createUvAnalyzer();
  c.add(0,0, 1,0, 0,1, 0,0,0, 1,0,0, 0,1,0, 0);
  c.add(0,0, 1,0, 0,1, 5,0,0, 6,0,0, 5,1,0, 1);
  const mats = c.finish();
  assert.equal(mats.overlap.pairs, 0);
  assert.equal(mats.islands, 2);

  // Collapsed UV face counts as degenerate and adds no overlap area.
  const d = createUvAnalyzer();
  d.add(0.2,0.2, 0.2,0.2, 0.2,0.2, 0,0,0, 1,0,0, 0,1,0, 0);
  const deg = d.finish();
  assert.equal(deg.degenerate, 1);
  assert.equal(deg.degenerateRatio, 1);
  assert.equal(deg.area, 0);
  assert.equal(deg.overlap.verdict, 'NO_OVERLAP');
});

test('UV analyzer marks overlap as skipped above the triangle cap', () => {
  const a = createUvAnalyzer({maxOverlap: 1});
  a.add(0,0, 1,0, 0,1, 0,0,0, 1,0,0, 0,1,0, 0);
  a.add(0,0, 1,0, 0,1, 5,0,0, 6,0,0, 5,1,0, 0);
  const r = a.finish();
  assert.equal(r.overlapSkipped, true);
  assert.equal(r.overlap, null);
});

test('UV analyzer reports quality defects and texel density', () => {
  const analyzer = createUvAnalyzer({texSizes: new Map([[0, {w:1000, h:1000}]])});
  analyzer.add(0,0, 1,0, 0,1, 0,0,0, 1,0,0, 0,1,0, 0);
  analyzer.add(0.2,0.2, 0.7,0.2, 0.2,0.2001, 0,0,0, 10,0,0, 0,10,0, 0);
  analyzer.add(0.4,0.4, 0.5,0.4, 0.4,0.45, 0,0,0, 1,0,0, 0,1,0, 0);
  analyzer.add(0,0, 0,1, 1,0, 5,0,0, 5,1,0, 6,0,0, 0);
  const r = analyzer.finish();
  assert.equal(r.quality.outCanvas, 0);
  assert.equal(r.quality.needle, 1);
  assert.equal(r.quality.distorted >= 1, true);
  assert.equal(r.quality.flipped, 1);
  assert.ok(r.texel.median > 0);
  assert.ok(r.texel.islands.worst <= r.texel.islands.median);

  const outside = createUvAnalyzer();
  outside.add(1.2,0, 2,0, 1.2,1, 0,0,0, 1,0,0, 0,1,0, 0);
  assert.equal(outside.finish().quality.outCanvas, 1);
});
import {selfIntersectionStats} from './inspectSelfint.mjs';
test('strict crossings exclude contact and never report truncated scans as clean', () => {
  const probe = (z, opts) => selfIntersectionStats([{position:[
    0,0,0, 2,0,0, 0,2,0, .5,.5,z, .5,.5,1, 3,3,1
  ]}], opts);
  assert.equal(probe(-1).pairs, 1);
  assert.deepEqual(probe(-1).samples, [[0,1,2,3,4,5]]);
  const split = selfIntersectionStats([
    {base:0, position:[0,0,0, 2,0,0, 0,2,0], indices:[2,1,0]},
    {base:3, position:[.5,.5,-1, .5,.5,1, 3,3,1]}
  ]);
  assert.deepEqual(split.samples, [[2,1,0,3,4,5]]);
  assert.deepEqual(probe(0).samples, []);
  assert.equal(probe(0).pairs, 0);
  assert.equal(probe(1).pairs, 0);
  assert.equal(probe(-1,{maxCandidatePairs:0}).skipped,true);
  assert.equal(probe(-1,{maxTriangles:1}).skipped,true);
});

test('UV overview fits two bounding corners and keeps OBJ and glTF origins distinct', () => {
  const box = [{uv:[0,0,1,1]}];
  assert.deepEqual(uvProjection(box,0,true,false)(0,0),[20,20]);
  assert.deepEqual(uvProjection(box,0,true,true)(0,0),[20,300]);
  const local = uvProjection([{uv:[0,0,0.5,0,0,0.5]}],320,false,true);
  assert.deepEqual(local(0.5,0.5),[620,20]);
});

test('heat covers unsampled faces and preserves collapsed-face priority', () => {
  const analyzer = createUvAnalyzer({maxOverlap:0});
  for (let id=0;id<300;id++) {
    analyzer.add(0,0, 0,0, 0,0, 0,0,0, 1,0,0, 0,1,0, 0, {id});
  }
  analyzer.finish();
  assert.equal(analyzer.samples.UV_DEGENERATE.length,256);
  assert.equal(analyzer.heat.size,300);
  assert.equal(analyzer.heat.get(299),2);
});

test('continuous UV scales preserve face IDs, physical density and missing data', () => {
  const a = createUvAnalyzer({texSizes:new Map([[0,{w:2048,h:512}]])});
  for (const [id,s] of [[1,0.5],[2,1],[3,2],[4,0]]) {
    a.add(0,0, 1,0, 0,1, 0,0,0, s,0,0, 0,s,0, 0, {id});
  }
  const model = {uv:a.finish(5),uvScales:a.scales};
  assert.deepEqual([...a.scales.stretch],[0,0.5,1,2,0]);
  assert.deepEqual([...a.scales.density],[0,2048,1024,512,0]);
  const chart = a.scales.islandOf.get(a.scales.faceById[1]);
  assert.deepEqual(chart.map(face=>face.id),[1,2,3,4]);
  assert.deepEqual(a.scales.islandStats.get(chart).faces,4);
  assert.equal(a.scales.islandStats.get(chart).uvArea,2);
  assert.equal(a.scales.islandStats.get(chart).density > 0,true);
  const island = a.scales.islandStats.get(chart);
  const overlay = islandScaleOverlay(
    {reference:1, value: id => a.scales.stretch[id]},
    {uvScales:a.scales}, 'stretch', [chart]);
  assert.equal(overlay.value(1), island.stretch);
  assert.equal(overlay.value(3), island.stretch);
  assert.equal(overlay.value(0), a.scales.stretch[0]);
  const bare = createUvAnalyzer();
  const bareFaces = [0,1].map(id => ({id, verts:[0,1,2]}));
  for (const face of bareFaces)
    bare.add(0,0,1,0,0,1,0,0,0,1,0,0,0,1,0,0,face);
  bare.finish();
  assert.equal(islandScaleOverlay(
    {reference:1, value:id => 0},
    {uvScales: bare.scales}, 'density',
    [bare.scales.islandOf.get(bareFaces[0])]), null);
  assert.equal(faceScale(model,'density').reference,1024);
  model.uvs = 3;
  assert.equal(faceScale(model,'density').reference,0);
  assert.equal(faceScale(model,'density',2048).value(3),1024);
  assert.equal(faceScale(model,'density',2048).value(4),0);
  const obj = {uvs:3,uvScales:bare.scales};
  const charts = [bare.scales.islandOf.get(bareFaces[0])];
  assert.equal(islandScaleOverlay({value:()=>0},obj,'density',charts),null);
  assert.equal(islandScaleOverlay({value:()=>0},obj,'density',charts,512).value(0),512);
});

test('continuous UV ramp is symmetric, clamps extremes and excludes unmeasured faces', () => {
  assert.deepEqual([0,0.1,0.5,1,2,10,Infinity].map(x=>rampPosition(x,1)),
    [null,0,0.25,0.5,0.75,1,null]);
  assert.equal(rampPosition(2,1,0.5),1);
  assert.equal(rampPosition(1,0),null);
});

test('island ranks use full charts, stable ties and missing density last',()=>{
  const islandStats = new Map([
    [[{id:0},{id:1}],{id:1,stretch:2,uvArea:0.25,worldArea:1}],
    [[{id:2}],{id:2,stretch:0.5,uvArea:1,worldArea:1}],
    [[{id:3}],{id:3,stretch:null,uvArea:0,worldArea:0}]
  ]);
  const model = {uvs:6,uvScales:{islandStats},uvHeat:new Map([[0,3],[1,2]])};
  assert.ok(islandRows(model).every(row=>row.density===null));
  const rows = islandRows(model,1024);
  const order = (key,asc)=>rankIslands(rows,key,asc).map(row=>row.id);
  assert.deepEqual(order('stretch',true),[2,1,3]);
  assert.deepEqual(order('density'),[2,1,3]);
  assert.deepEqual(order('density',true),[1,2,3]);
  assert.deepEqual(order('area',true),[3,1,2]);
  assert.deepEqual(order('defects'),[1,2,3]);
  assert.deepEqual(rows.map(r=>r.defects),[2,0,0]);
});

test('island filters combine inclusive bounds and distinguish overlap from crossing heat',()=>{
  for (const maxOverlap of [0,10]) {
    const a=createUvAnalyzer({maxOverlap});
    for (const [id,u] of [0,0,2].entries())
      a.add(u,0,u+1,0,u,1,0,0,id,1,0,id,0,1,id,0,{id});
    const uv=a.finish();
    a.heat.set(2,3);
    const rows=islandRows({uv,uvHeat:a.heat,uvScales:a.scales});
    assert.equal(filterIslands(rows,{overlap:'yes'}).length,maxOverlap?2:0);
    assert.equal(filterIslands(rows,{overlap:'no'}).length,maxOverlap?1:0);
    assert.equal(filterIslands(rows,{overlap:'unknown'}).length,maxOverlap?0:3);
    assert.equal(filterIslands(rows,{minArea:.5,maxArea:.5,minStretch:1,maxStretch:1}).length,3);
    assert.equal(filterIslands(rows,{maxArea:.49,overlap:'yes'}).length,0);
    assert.equal(filterIslands([{stretch:null}],{maxStretch:1}).length,0);
  }
});

test('isolation preserves corner order, reordered IDs, missing UVs and repeated changes',()=>{
  const index = new Uint32Array(12);
  const ids = new Uint32Array([12,14,15]);
  assert.equal(partitionIslandCorners(index,ids,new Set([14,15,13])),6);
  assert.deepEqual([...index],[3,4,5,6,7,8,9,10,11,0,1,2]);
  assert.equal(partitionIslandCorners(index,ids,new Set([12])),3);
  assert.deepEqual([...index.slice(0,3)],[0,1,2]);
  assert.equal(partitionIslandCorners(index,ids,new Set()),0);
  assert.equal(new Set(index).size,12);
});

test('UV seam pairing, continuity, split GLB vertices, OBJ identity and ambiguous edges',()=>{
  const xyz=[0,0,0,3,4,0,0,4,0,3,4,0,0,0,0,3,0,0,1,0,1];
  const a={verts:[0,1,2],uv:[0,0,1,1,0,1]},b={verts:[3,4,5],uv:[1,1,0,0,1,0]};
  const c={verts:[0,1,6],uv:[0,0,1,0,1,1]};
  const A=[a], B=[b], C=[c];
  const scales={faceById:[a,b],islandOf:new Map([[a,A],[b,B],[c,C]])};
  const read=(obj=false)=>boundarySelection(uvBoundaries(scales,xyz,obj),[A,B]);
  assert.equal(read().length,0);
  b.uv[0]=0.8;
  assert.equal(read(true).length,0);
  assert.equal(read().length,5);
  assert.equal(read().open,14);
  const side=read().neighbors.get(B)[0];
  assert.equal(side.mate.mate,side);
  assert.equal(side.mate.face,b);
  b.verts=[1,0,5];
  assert.equal(read(true).length,5);
  scales.faceById.push(c);
  assert.equal(read().ambiguous,1);
  assert.equal(read().neighbors.size,0);
  assert.equal(segmentDistance(2,3,[0,0],[4,0]),3);
});

test('seam paths split at branches, disconnected components and UV jumps, including cycles',()=>{
  const link=(a,b,w=1)=>({edge:{ends:[a,b],length:w},i:0,j:1,face:{id:0,uv:[a,0,b,0]},
    mate:{i:0,j:1,face:{id:1,uv:[1,a+2,1,b+2]}}});
  const read=edges=>seamChains(edges,[0.5,2]);
  const ab=link(0,1),bc=link(2,1),ca=link(2,0);
  const result=read([bc,link(3,4),ab]);
  assert.equal(result.shared,3);
  assert.equal(result.continuity,2/3);
  assert.deepEqual(result.chains[0].stretch,[0.5,2]);
  assert.equal(read([ab,bc,ca]).chains[0].closed,true);
  assert.equal(read([ab,bc,link(1,3)]).chains.length,3);
  assert.ok(seamAlignment([ab,bc]).rms<1e-12);
  bc.mate.face.uv[3]+=1;
  assert.equal(read([ab,bc]).chains.length,2);
  assert.ok(seamAlignment([ab,bc]).rms>0.1);
  assert.equal(seamAlignment([]),null);
  const heavy=link(1,2,3);
  heavy.face.id=2;
  const weighted=seamChains([ab,heavy],[0.5,0,1.2]);
  assert.deepEqual(weighted.chains[0].stretch,[1.2,null]);
  assert.equal(weighted.chains[0].length,4);
});

test('join preview separates rigid overlap, midpoint flips and collapse without editing source',()=>{
  const a={verts:[0,1,2],uv:[0,0,1,0,0,1]},b={verts:[0,1,3],uv:[0,0,1,0,0,-1]};
  const chain={edges:[{face:a,i:0,j:1,mate:{face:b,i:0,j:1}}],length:1};
  const fit={transform:(x,y)=>[x,y]};
  const read=(limit)=>joinRisk([a],[b],chain,fit,null,true,true,limit);
  const clean=read();
  assert.equal(clean.area,0);
  assert.equal(clean.flips,0);
  b.uv=[0,0,1,0,0,1];
  const overlap=read();
  assert.equal(overlap.area,0.5);
  assert.equal(overlap.polygons.length,1);
  assert.ok(compareJoins({risk:clean},{risk:overlap})<0);
  assert.equal(read(0),null);
  b.uv=[0,2,1,2,0,3];
  assert.equal(read().collapsed,1);
  b.uv=[0,3,1,3,0,4];
  assert.equal(read().flips,1);
  assert.deepEqual(a.uv,[0,0,1,0,0,1]);
});

test('local relaxation keeps seam fixed and diffuses displacement without changing source',()=>{
  const a={verts:[0,1,2],uv:[0,0,1,0,0,1]},b={verts:[0,1,3],uv:[0,3,1,3,0,1]};
  const chain={edges:[{face:a,i:0,j:1,mate:{face:b,i:0,j:1}}]};
  const read=mode=>joinRisk([a],[b],chain,{transform:(x,y)=>[x,y]},null,true,true,100,mode);
  const rigid=read('rigid'),snap=read('snap'),relax=read('relax');
  assert.equal(rigid.distortion,0);
  assert.equal(snap.flips,1);
  assert.ok(snap.area>0);
  assert.equal(relax.flips,0);
  assert.equal(relax.area,0);
  assert.equal(relax.distortion,0);
  assert.deepEqual(relax.mapped.get(a).slice(0,4),snap.mapped.get(b).slice(0,4));
  assert.deepEqual(a.uv,[0,0,1,0,0,1]);
});

test('adaptive join rejects unsafe trials, retains midpoint ties and falls back on missing data',async()=>{
  const rigid={area:1},snap={area:0.5,distortion:0.2,flips:0,collapsed:0};
  const run=(base,trial)=>adaptiveJoin(rigid,base,()=>trial);
  for (const trial of [null,{...snap,flips:1},{...snap,collapsed:1},{...snap,area:0.51},snap]) {
    const r=await run(snap,trial);
    assert.equal(r.best,snap);
    assert.equal(r.total,12);
  }
  const unsafe={...snap,flips:1};
  assert.equal((await run(unsafe,unsafe)).best,rigid);
  assert.equal((await run({...snap,area:2},{...snap,area:1.1})).best,rigid);
  const r=await adaptiveJoin(rigid,snap,(passes,strength)=>({...snap,distortion:0.19+Math.abs(strength-0.5)+Math.abs(passes-2)}));
  assert.deepEqual([r.passes,r.strength],[2,0.5]);
});

test('batch only credits fully checked closed seams without residual overlap',()=>{
  const rigid={area:0},best={area:0,degenerate:0};
  assert.equal(joinCategory({best,unchecked:0},rigid),0);
  assert.equal(joinCategory({best:{...best,area:0.001}},rigid),1);
  assert.equal(joinCategory({best:{...best,degenerate:1}},rigid),1);
  assert.equal(joinCategory({best:rigid},rigid),2);
  assert.equal(joinCategory({best,unchecked:1},rigid),3);
  assert.equal(joinCategory(null,rigid),3);
});

const joinFace = (id,verts,uv)=>({id,verts,uv});
const joinLink = (a,b,length=1)=>({edges:[{face:a,i:0,j:1,mate:{face:b,i:0,j:1},
  edge:{ends:a.verts.slice(0,2),length}}],length});
const identityFit = {transform:(x,y)=>[x,y],rms:0};

test('join trial separates rigid-clean but post-snap overlap and accepts a clean pair',()=>{
  const a=joinFace(0,[0,1,2],[0,0,1,0,0,1]);
  const clean=joinFace(1,[0,1,3],[0,0,1,0,0,-1]);
  const ok=joinTrial([a],[clean],joinLink(a,clean),identityFit,null,{obj:true});
  assert.equal(ok.accepted,true);
  assert.deepEqual(ok.reasons,[]);
  assert.equal(ok.metrics.ratio,0);
  assert.equal(ok.metrics.selfArea,0);
  assert.equal(ok.metrics.rotationDeg,0);
  assert.deepEqual(ok.updates.map(u=>u.face),[a,clean]);
  // Same seam edge, but the snaps pull both banks into each other: rigid overlap is 0.
  const edit=joinFace(2,[0,1,3],[0.6,0.6,1.6,0.6,0.6,1.5]);
  const rigid=joinRisk([a],[edit],joinLink(a,edit),identityFit,null,true);
  assert.equal(rigid.area,0);
  const bad=joinTrial([a],[edit],joinLink(a,edit),identityFit,null,{obj:true});
  assert.equal(bad.accepted,false);
  assert.ok(bad.reasons.includes('overlap'));
  assert.ok(bad.metrics.ratio>0.1);
  assert.deepEqual(a.uv,[0,0,1,0,0,1]);
  assert.deepEqual(edit.uv,[0.6,0.6,1.6,0.6,0.6,1.5]);
});

test('join trial rejects conflicts with any other island after the move',()=>{
  const a=joinFace(0,[0,1,2],[0,0,1,0,0,1]);
  const b=joinFace(1,[0,1,3],[0,0,1,0,0,-1]);
  const chain=joinLink(a,b);
  const hit=joinTrial([a],[b],chain,identityFit,null,{obj:true,others:[{uv:[0,-0.9,1,-0.9,0,-0.1]}]});
  assert.equal(hit.accepted,false);
  assert.deepEqual(hit.reasons,['third-party']);
  assert.ok(hit.metrics.thirdArea>0);
  assert.equal(hit.updates,null);
  const far=joinTrial([a],[b],chain,identityFit,null,{obj:true,others:[{uv:[5,5,6,5,5,6]}]});
  assert.equal(far.accepted,true);
  assert.equal(far.metrics.thirdArea,0);
});

test('join trial protects texture direction while recording rotation and local deviation',()=>{
  const a=joinFace(0,[0,1,2],[0,0,1,0,0,1]);
  const b=joinFace(1,[0,1,3],[0,0,0,1,1,0]);
  const chain=joinLink(a,b);
  const fit=seamAlignment(chain.edges);
  assert.ok(Math.abs(rigidRotationDeg(fit)+90)<1e-9);
  const trial=joinTrial([a],[b],chain,fit,null,{obj:true});
  assert.equal(trial.accepted,false);
  assert.deepEqual(trial.reasons,['rotation']);
  assert.ok(Math.abs(trial.metrics.rotationDeg+90)<1e-9);
  assert.ok(trial.metrics.directionB.mean>80);
  assert.ok(trial.metrics.directionA.mean<1e-6);
  const relaxed=joinTrial([a],[b],chain,fit,null,{obj:true,limits:{maxRotateDeg:180}});
  assert.equal(relaxed.accepted,true);
  assert.equal(relaxed.metrics.ratio,0);
  assert.equal(relaxed.metrics.flips,0);
});

test('join strategies rank longest seam, low risk and actual gain differently',()=>{
  const clean={flips:0,collapsed:0,degenerate:0,ratio:0};
  const risky={flips:1,collapsed:0,degenerate:0,ratio:0};
  const mk=(length,risk,benefit)=>({chain:{length},fit:{rms:0},risk,benefit});
  const x=mk(5,risky,1), y=mk(1,clean,3), w=mk(2,{...clean,ratio:0.01},5);
  const pick=strategy=>[x,y,w].sort((p,q)=>compareJoinCandidates(strategy,p,q))[0];
  assert.equal(pick('longest'),x);
  assert.equal(pick('lowRisk'),y);
  assert.equal(pick('gain'),w);
  assert.throws(()=>compareJoinCandidates('unknown',x,y));
  assert.ok(joinBenefit({length:1},[{uv:[0,0,1,0,0,1]}],[{uv:[0,0,2,0,0,2]}])>0);
});

test('join plan applies accepted trials, rejects conflicts and leaves rejected UV untouched',()=>{
  const A=joinFace(0,[0,1,2],[0,0,1,0,0,1]);
  const B=joinFace(1,[0,1,3],[0,0,1,0,0,-1]);
  const C=joinFace(2,[4,5,6],[5,-0.8,6,-0.8,5,-1.5]);
  const D=joinFace(3,[4,5,7],[5,-0.8,6,-0.8,5,0.1]);
  const E=joinFace(4,[8,9,10],[5,-0.8,6,-0.8,5,-0.1]);
  const chA=[A],chB=[B],chC=[C],chD=[D],chE=[E];
  const plan=runJoinPlan([chA,chB,chC,chD,chE],
    [{a:chA,b:chB,chain:joinLink(A,B,2)},{a:chC,b:chD,chain:joinLink(C,D,1)}],null,
    {strategy:'longest',obj:true,idOf:chart=>chart[0].id});
  assert.equal(plan.summary.islandsBefore,5);
  assert.equal(plan.summary.islandsAfter,4);
  assert.equal(plan.summary.accepted,1);
  assert.equal(plan.summary.rejected,1);
  assert.equal(plan.summary.seamRemoved,2);
  assert.equal(plan.decisions[0].status,'accepted');
  assert.equal(plan.decisions[1].status,'rejected');
  assert.deepEqual(plan.decisions[1].reasons,['third-party']);
  const applied=new Set(plan.accepted.flatMap(row=>row.trial.updates.map(u=>u.face)));
  assert.deepEqual([...applied],[A,B]);
  assert.ok(!applied.has(C)&&!applied.has(D)&&!applied.has(E));
  assert.equal(plan.decisions[1].trial.updates,null);
});

test('fixture weld reference matrix keeps gates honest across all three strategies',()=>{
  const text=fs.readFileSync(new URL('../fixtures/uv/weld_reference/ref.obj',import.meta.url),'utf8');
  const model=inspectObjText(text);
  const xyz=model.parts[0].position, scales=model.uvScales;
  const charts=[...scales.islandStats.keys()];
  const idOf=chart=>scales.islandStats.get(chart).id;
  const index=uvBoundaries(scales,xyz,true);
  const candidates=[];
  for (const a of charts) for (const [b,sides] of boundarySelection(index,[a]).neighbors) {
    if (idOf(b)<=idOf(a)) continue;
    for (const chain of seamChains(sides,scales.stretch).chains) {
      const fit=seamAlignment(chain.edges);
      if (fit) candidates.push({a,b,chain,fit,benefit:joinBenefit(chain,a,b)});
    }
  }
  assert.equal(model.tri,2233);
  assert.equal(charts.length,22);
  assert.equal(candidates.length,11);
  const summaries=JOIN_STRATEGIES.map(strategy=>
    runJoinPlan(charts,candidates,xyz,{strategy,obj:true,idOf,trial:{limits:{maxRotateDeg:15}}}));
  for (const plan of summaries) {
    assert.equal(plan.summary.accepted,4);
    assert.equal(plan.summary.islandsAfter,18);
    assert.ok(plan.summary.seamRemoved>0.28&&plan.summary.seamRemoved<0.30);
    assert.equal(plan.summary.flips,0);
    assert.equal(plan.summary.selfArea,0);
    assert.equal(plan.summary.thirdArea,0);
    assert.ok(plan.decisions.filter(d=>d.status==='rejected').every(d=>d.reasons.includes('rotation')));
  }
  const relaxed=runJoinPlan(charts,candidates,xyz,{strategy:'lowRisk',obj:true,idOf,
    trial:{limits:{maxRotateDeg:180}}});
  assert.equal(relaxed.summary.accepted,10);
  assert.equal(relaxed.summary.islandsAfter,12);
  assert.ok(relaxed.summary.seamRemoved>0.48);
  const rejected=relaxed.decisions.find(d=>d.status==='rejected');
  assert.deepEqual(rejected.reasons,['face-distortion']);
  assert.ok(rejected.trial.metrics.maxFaceRatio>3);
  assert.ok(rejected.trial.metrics.distortion<0.01);
});

test('join trial can take the local relaxation preview instead of raw midpoint snap',()=>{
  const a=joinFace(0,[0,1,2],[0,0,1,0,0,1]);
  const b=joinFace(1,[0,1,3],[0,3,1,3,0,1]);
  const chain=joinLink(a,b);
  const snap=joinTrial([a],[b],chain,identityFit,null,{obj:true});
  assert.equal(snap.accepted,false);
  assert.ok(snap.reasons.includes('flip'));
  assert.equal(snap.updates,null);
  const relax=joinTrial([a],[b],chain,identityFit,null,{obj:true,mode:'relax'});
  assert.equal(relax.accepted,true);
  assert.deepEqual(relax.reasons,[]);
  assert.equal(relax.metrics.flips,0);
  assert.equal(relax.metrics.ratio,0);
  assert.ok(relax.updates.length===2);
});

test('join trial reports adjacent island overlap separately from remote conflicts',()=>{
  const a=joinFace(0,[0,1,2],[0,0,1,0,0,1]);
  const b=joinFace(1,[0,1,3],[0,0,1,0,0,-1]);
  const chain=joinLink(a,b);
  const strip={uv:[0,-0.9,1,-0.9,0,-0.1]};
  const near=joinTrial([a],[b],chain,identityFit,null,{obj:true,others:[],adjacent:[strip]});
  assert.equal(near.accepted,true);
  assert.ok(near.metrics.neighborArea>0);
  assert.equal(near.metrics.thirdArea,0);
  const remote=joinTrial([a],[b],chain,identityFit,null,{obj:true,others:[strip],adjacent:[]});
  assert.equal(remote.accepted,false);
  assert.deepEqual(remote.reasons,['third-party']);
  assert.equal(remote.metrics.neighborArea,0);
});

const loopSides=(A,B,ai,bi,ends,length)=>{
  const edge={length,kind:'seam',ends};
  const a={chart:A.chart,face:A.face,i:ai[0],j:ai[1],edge};
  const b={chart:B.chart,face:B.face,i:bi[0],j:bi[1],edge};
  a.mate=b; b.mate=a;
  return [a,b];
};

test('join loop re-discovers seams and chains a three-island boundary together',()=>{
  const A=joinFace(0,[0,1,2],[0,0,1,0,0,1]);
  const B=joinFace(1,[0,1,3],[0,0.01,1,0.01,0,-0.99]);
  const C=joinFace(2,[1,3,4],[1,0.02,0,-0.98,1.5,-0.48]);
  const chA=[A],chB=[B],chC=[C];
  const [sideA,sideBab]=loopSides({chart:chA,face:A},{chart:chB,face:B},[0,1],[0,1],[0,1],1);
  const [sideBbc,sideC]=loopSides({chart:chB,face:B},{chart:chC,face:C},[1,2],[0,1],[1,3],Math.SQRT2);
  const index=new Map([[chA,[sideA]],[chB,[sideBab,sideBbc]],[chC,[sideC]]]);
  for (const strategy of JOIN_STRATEGIES) {
    const loop=runJoinLoop([chA,chB,chC],index,[],null,
      {obj:true,strategy,idOf:chart=>chart[0].id});
    assert.equal(loop.summary.islandsBefore,3);
    assert.equal(loop.summary.islandsAfter,1);
    assert.equal(loop.summary.accepted,2);
    assert.equal(loop.summary.rejected,0);
    assert.equal(loop.summary.thirdArea,0);
    assert.equal(loop.summary.unresolvedOverlap,0);
    assert.ok(loop.summary.neighborArea>0);
    assert.equal(loop.groups.length,1);
    assert.equal(loop.groups[0].label,'0+1+2');
    // A-B snap also moves B's corner shared with C: the final UV stays welded.
    const uvB=loop.uv.get(B), uvC=loop.uv.get(C);
    assert.ok(Math.abs(uvB[1])<1e-9&&Math.abs(uvB[3])<1e-9);
    assert.ok(Math.abs(uvB[1]-uvC[1])<1e-9&&Math.abs(uvB[5]-uvC[3])<1e-9);
  }
});

test('join loop rejects a remote island conflict and keeps the rejected UV untouched',()=>{
  const A=joinFace(0,[0,1,2],[0,0,1,0,0,1]);
  const B=joinFace(1,[0,1,3],[0,0,1,0,0,-1]);
  const C=joinFace(2,[4,5,6],[5,-0.8,6,-0.8,5,-1.5]);
  const D=joinFace(3,[4,5,7],[5,-0.8,6,-0.8,5,0.1]);
  const E=joinFace(4,[8,9,10],[5,-0.8,6,-0.8,5,-0.1]);
  const chA=[A],chB=[B],chC=[C],chD=[D],chE=[E];
  const [sideA,sideBab]=loopSides({chart:chA,face:A},{chart:chB,face:B},[0,1],[0,1],[0,1],2);
  const [sideC,sideD]=loopSides({chart:chC,face:C},{chart:chD,face:D},[0,1],[0,1],[4,5],1);
  const index=new Map([[chA,[sideA]],[chB,[sideBab]],[chC,[sideC]],[chD,[sideD]],[chE,[]]]);
  const loop=runJoinLoop([chA,chB,chC,chD,chE],index,[],null,
    {strategy:'longest',obj:true,idOf:chart=>chart[0].id});
  assert.equal(loop.summary.accepted,1);
  assert.equal(loop.summary.rejected,1);
  assert.equal(loop.summary.islandsAfter,4);
  assert.ok(!loop.uv.has(C)&&!loop.uv.has(D)&&!loop.uv.has(E));
  assert.equal(loop.decisions.find(d=>d.status==='rejected').reasons[0],'third-party');
});

test('fixture weld reference loop matches the static plan and resolves all overlaps',()=>{
  const text=fs.readFileSync(new URL('../fixtures/uv/weld_reference/ref.obj',import.meta.url),'utf8');
  const model=inspectObjText(text);
  const xyz=model.parts[0].position, scales=model.uvScales;
  const charts=[...scales.islandStats.keys()];
  const idOf=chart=>scales.islandStats.get(chart).id;
  const index=uvBoundaries(scales,xyz,true);
  const strict=runJoinLoop(charts,index,scales.stretch,xyz,
    {strategy:'lowRisk',obj:true,idOf,trial:{limits:{maxRotateDeg:15}}});
  assert.equal(strict.summary.accepted,4);
  assert.equal(strict.summary.islandsAfter,18);
  assert.equal(strict.summary.unresolvedOverlap,0);
  assert.equal(strict.summary.neighborArea,0);
  const relaxed=runJoinLoop(charts,index,scales.stretch,xyz,
    {strategy:'gain',obj:true,idOf,trial:{limits:{maxRotateDeg:180}}});
  assert.equal(relaxed.summary.accepted,10);
  assert.equal(relaxed.summary.islandsAfter,12);
  assert.equal(relaxed.summary.unresolvedOverlap,0);
  assert.equal(relaxed.decisions.find(d=>d.status==='rejected').reasons[0],'face-distortion');
});

test('join trial auto mode keeps midpoint when safe and searches relaxation otherwise',()=>{
  const a=joinFace(0,[0,1,2],[0,0,1,0,0,1]);
  const clean=joinFace(1,[0,1,3],[0,0,1,0,0,-1]);
  const ok=joinTrial([a],[clean],joinLink(a,clean),identityFit,null,{obj:true,mode:'auto'});
  assert.equal(ok.accepted,true);
  assert.deepEqual(ok.chosen,{mode:'snap',passes:0,strength:0,tried:1});
  const flip=joinFace(2,[0,1,3],[0,3,1,3,0,1]);
  const snap=joinTrial([a],[flip],joinLink(a,flip),identityFit,null,{obj:true});
  assert.equal(snap.accepted,false);
  const auto=joinTrial([a],[flip],joinLink(a,flip),identityFit,null,{obj:true,mode:'auto'});
  assert.equal(auto.accepted,true);
  assert.equal(auto.chosen.mode,'relax');
  assert.ok(auto.chosen.passes>0&&auto.chosen.strength>0);
  assert.ok(auto.chosen.tried>1);
  assert.equal(auto.metrics.flips,0);
  assert.equal(auto.updates.length,2);
});

test('fixture weld reference auto loop welds all pairs once rotation protection is relaxed',()=>{
  const text=fs.readFileSync(new URL('../fixtures/uv/weld_reference/ref.obj',import.meta.url),'utf8');
  const model=inspectObjText(text);
  const xyz=model.parts[0].position, scales=model.uvScales;
  const charts=[...scales.islandStats.keys()];
  const idOf=chart=>scales.islandStats.get(chart).id;
  const index=uvBoundaries(scales,xyz,true);
  const strict=runJoinLoop(charts,index,scales.stretch,xyz,
    {strategy:'lowRisk',obj:true,idOf,trial:{mode:'auto',limits:{maxRotateDeg:15}}});
  assert.equal(strict.summary.accepted,4);
  assert.equal(strict.summary.islandsAfter,18);
  const auto=runJoinLoop(charts,index,scales.stretch,xyz,
    {strategy:'lowRisk',obj:true,idOf,trial:{mode:'auto',limits:{maxRotateDeg:180}}});
  assert.equal(auto.summary.accepted,11);
  assert.equal(auto.summary.rejected,0);
  assert.equal(auto.summary.islandsAfter,11);
  assert.ok(auto.summary.seamRemoved>0.503);
  assert.equal(auto.summary.unresolvedOverlap,0);
  assert.equal(auto.summary.flips,0);
  assert.equal(auto.summary.thirdArea,0);
  assert.ok(auto.accepted.some(row=>row.trial.chosen.mode==='relax'));
  for (const row of auto.accepted) {
    assert.ok(row.trial.chosen);
    assert.ok(row.trial.metrics.maxFaceRatio<=2);
  }
});

test('join loop backtracks the last merge when it paints the atlas into residual overlap',()=>{
  const A=joinFace(0,[0,1,2],[0,0,1,0,0,1]);
  const B=joinFace(1,[0,1,3],[0,0.1,1,0.1,0.5,-0.9]);
  const C=joinFace(2,[1,3,4],[1.02,0.11,0.52,-0.89,1.3,-0.6]);
  const D=joinFace(3,[20,21,22],[1.1,-0.55,1.2,-0.58,1.05,-0.62]);
  const chA=[A],chB=[B],chC=[C],chD=[D];
  const [sideA,sideBab]=loopSides({chart:chA,face:A},{chart:chB,face:B},[0,1],[0,1],[0,1],1);
  const [sideBbc,sideC]=loopSides({chart:chB,face:B},{chart:chC,face:C},[1,2],[0,1],[1,3],Math.hypot(0.5,1));
  const index=new Map([[chA,[sideA]],[chB,[sideBab,sideBbc]],[chC,[sideC]],[chD,[]]]);
  const base={obj:true,idOf:chart=>chart[0].id};

  // Greedy baseline: A-B passes as a neighbour-overlap merge, then AB-C is
  // blocked by the remote island D and the residual strip AB/C is left open.
  const greedy=runJoinLoop([chA,chB,chC,chD],index,[],null,
    {...base,strategy:'longest',maxBacktracks:0});
  assert.equal(greedy.summary.accepted,1);
  assert.equal(greedy.summary.islandsAfter,3);
  assert.equal(greedy.summary.backtracks,0);
  assert.ok(greedy.summary.neighborArea>0);
  assert.ok(greedy.summary.unresolvedOverlap-greedy.summary.baselineOverlap>0.02);
  assert.ok(greedy.uv.has(A)&&greedy.uv.has(B));

  for (const strategy of JOIN_STRATEGIES) {
    const loop=runJoinLoop([chA,chB,chC,chD],index,[],null,{...base,strategy});
    assert.equal(loop.summary.accepted,0);
    assert.equal(loop.summary.islandsAfter,4);
    assert.equal(loop.summary.reverted,1);
    assert.equal(loop.summary.backtracks,1);
    assert.equal(loop.summary.seamRemoved,0);
    assert.equal(loop.uv.size,0);
    assert.ok(Math.abs(loop.summary.unresolvedOverlap-loop.summary.baselineOverlap)<1e-9);
    const reverted=loop.decisions.find(d=>d.status==='reverted');
    assert.deepEqual(reverted.reasons,['unresolved-overlap']);
    assert.equal(reverted.aId,'0');
    assert.equal(reverted.bId,'1');
    // The blocked candidates stay on record so the failure is traceable.
    assert.ok(loop.decisions.some(d=>d.status==='rejected'&&d.reasons.includes('third-party')));
  }

  // Raising the tolerated residual overlap keeps the greedy merge instead.
  const loose=runJoinLoop([chA,chB,chC,chD],index,[],null,
    {...base,strategy:'longest',maxUnresolvedRatio:0.05});
  assert.equal(loose.summary.accepted,1);
  assert.equal(loose.summary.backtracks,0);
  assert.equal(loose.summary.islandsAfter,3);
});
