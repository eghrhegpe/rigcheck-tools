// uv_preview.js 的 node 单测（2026-12-06）：纯选择逻辑，无 DOM / 无服务。
// 锁住 12-06 的回归：没跑过 multipart 的智能UV OBJ（registered=false）仍必须能开 3D 预览。
import { pickUvPreviewVariant } from './uv_preview.js';

let pass = 0, fail = 0;
const ok = (cond, label) => {
  if (cond) { pass++; console.log(`  ok ${label}`); }
  else { fail++; console.error(`  FAIL ${label}`); }
};
const v = (name, o = {}) => ({ name, dir: '资产/私服/生成源（tripo3d-p2）', format: 'obj', ...o });

{
  const r = pickUvPreviewVariant([
    v('私服/生成源（tripo3d-p2）/智能UV/角色-私服-v4-uv.obj', { registered: false }),
  ], '私服', '资产/私服/生成源（tripo3d-p2）');
  ok(!!r.uvObj, 'registered=false 的智能UV OBJ 仍被选中（3D 预览不需要分件读数）');
  ok(r.scope === 'outfit', '按服装收窄命中');
}

{
  const r = pickUvPreviewVariant([
    v('制服/生成源（tripo3d-p2）/智能UV/角色-制服.obj'),
    v('私服/生成源（tripo3d-p2）/智能UV/角色-私服.obj'),
  ], '私服', '资产/私服/生成源（tripo3d-p2）');
  ok(r.uvObj?.name.includes('角色-私服'), '先按生成源收窄，不拿到制服的件');
}

{
  const r = pickUvPreviewVariant([
    v('私服/生成源（tripo3d-p2）/原始/角色-uv.obj'),
    v('私服/生成源（tripo3d-p2）/智能UV/角色-私服.obj'),
  ], '私服', '资产/私服/生成源（tripo3d-p2）');
  ok(r.uvObj?.name.includes('智能UV/'), '智能UV 目录优先于文件名含 uv 的普通件');
}

{
  const r = pickUvPreviewVariant([
    v('私服/生成源（tripo3d-p2）/智能UV/坏件.obj', { broken: true }),
    v('私服/生成源（tripo3d-p2）/智能UV/好件.glb', { format: 'glb' }),
  ], '私服', '资产/私服/生成源（tripo3d-p2）');
  ok(r.pool.length === 0, '损坏件与非 OBJ 都不进候选');
  ok(r.uvObj === null, '没有候选时 uvObj=null，由调用方给提示');
}

{
  const r = pickUvPreviewVariant([
    v('居家服/生成源（tripo3d-p2）/智能UV/角色-居家.obj', { dir: '资产/寝衣装/生成源（tripo3d-p2）' }),
  ], '私服', '资产/私服/生成源（tripo3d-p2）');
  ok(r.pool.length === 0 && r.uvObj === null, '服装/生成源都不匹配时不跨归属借件');
}

{
  const r = pickUvPreviewVariant(undefined, '私服', '资产/私服/生成源（tripo3d-p2）');
  ok(r.pool.length === 0 && r.uvObj === null, '缺 variants 不抛，返回空候选');
}

console.log(`\n${pass} 通过 / ${fail} 失败`);
process.exit(fail ? 1 : 0);
