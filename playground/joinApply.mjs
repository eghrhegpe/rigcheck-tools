#!/usr/bin/env node
// Apply a join loop plan to an OBJ and re-inspect the written result.
import fs from 'node:fs';
import {inspectObjText} from './inspectObj.mjs';
import {uvBoundaries, runJoinLoop, JOIN_STRATEGIES} from './inspectMesh.mjs';
import {exportObjText} from './joinExport.mjs';

const args = process.argv.slice(2);
const value = (flag, fallback) => {
  const at = args.indexOf(flag);
  return at >= 0 && args[at + 1] !== undefined ? args[at + 1] : fallback;
};
const source = value('--obj', new URL('../fixtures/uv/weld_reference/ref.obj', import.meta.url).pathname);
const outPath = value('--out', 'joined.obj');
const reportPath = value('--report', null);
const strategy = value('--strategy', 'lowRisk');
const maxRotateDeg = Number(value('--max-rotate', '180'));
const mode = value('--mode', 'auto');

if (!JOIN_STRATEGIES.includes(strategy)) throw Error('unknown strategy: ' + strategy);
if (!['snap', 'relax', 'auto'].includes(mode)) throw Error('unknown mode: ' + mode);

const text = fs.readFileSync(source, 'utf8');
const model = inspectObjText(text);
const xyz = model.parts[0].position;
const scales = model.uvScales;
const charts = [...scales.islandStats.keys()];
const idOf = chart => scales.islandStats.get(chart).id;
const index = uvBoundaries(scales, xyz, true);
const loop = runJoinLoop(charts, index, scales.stretch, xyz,
  {strategy, obj: true, idOf, trial: {mode, limits: {maxRotateDeg}}});
const exported = exportObjText(model, loop.uv);
fs.writeFileSync(outPath, exported.text);
const after = inspectObjText(exported.text);
const summarize = m => ({
  islands: m.uvScales.islandStats.size,
  triangles: m.tri,
  overlapAreaFrac: m.uv.overlap?.areaFrac ?? 0,
  overlappedTris: m.uv.overlap?.overlappedTris ?? 0,
  flipped: m.uv.quality?.flipped ?? 0,
  needle: m.uv.quality?.needle ?? 0,
  degenerate: m.uv.degenerate ?? 0,
});
const report = {
  schema: 'playground/joinApply/v1',
  source,
  outPath,
  options: {strategy, maxRotateDeg, mode},
  before: summarize(model),
  loop: loop.summary,
  after: summarize(after),
  written: {faces: exported.faces, vt: exported.vt},
};
if (reportPath) fs.writeFileSync(reportPath, JSON.stringify(report, null, 2) + '\n');
const r = report;
console.log(`joinApply ${strategy} / ${mode} / ${maxRotateDeg}° · accepted ${r.loop.accepted} / reverted ${r.loop.reverted}` +
  ` · islands ${r.before.islands}→${r.after.islands} · overlap ${r.before.overlapAreaFrac.toPrecision(3)}→${r.after.overlapAreaFrac.toPrecision(3)}` +
  ` · flipped ${r.before.flipped}→${r.after.flipped} · wrote ${outPath}`);
if (reportPath) console.log('wrote', reportPath);
