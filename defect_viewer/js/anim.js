/* 动作页：读 animdefect / anim_summary，列出每段最坏帧，点开就地 3D 看逐帧撕裂。 */
import { esc } from './util.js';
import { matchNote } from './configs.js';

export function createAnimPane(ctx) {
  const { $, sevCss, getAsset, getOutfit, getGate, matchAssetDefect, openAnim3D } = ctx;

  return async function renderAnim() {
    const dir = getAsset()?.dir, a = getAsset();
    const body = $('animBody');
    if (!dir) { body.innerHTML = '<div class="irep">先在顶栏/抽屉选择资产。</div>'; $('animAsset').textContent = '未选资产'; return; }
    const anim = a?.anim_summary || {};
    const keys = Object.keys(anim);
    const hit = matchAssetDefect(a, 'animdefect_');
    const ads = hit.meta ? [hit.meta] : [];
    const animOutfit = hit.meta?.outfit || null;
    const curOutfit = getOutfit();
    const agate = a?.gate_mm || getGate();
    const summaryOutfit = animOutfit || a?.primary_outfit || null;
    if (curOutfit && animOutfit && animOutfit !== curOutfit) {
      // 头部必须先写再 early-return，否则会保留上一件的 gate/归属。
      $('animAsset').textContent = `gate ${agate ?? '—'}mm（${a?.gate_mm ? '指针件 身高×0.9%' : '缺省'}）｜ `
        + `归属 ${animOutfit}${hit.meta?.outfit_inferred ? '（推定）' : ''} ｜ 当前服装「${curOutfit}」无动作读数（已隐藏该归属的逐帧表）`;
      body.innerHTML = `<div class="guide info" data-testid="vw-anim-scope">当前服装「${esc(curOutfit)}」没有动作读数；
        已隐藏归属「${esc(animOutfit)}」的指针动作表与逐帧读数。</div>`;
      if (a.outfits?.some(o => o.name === animOutfit)) {
        const btn = document.createElement('button');
        btn.className = 'chipbtn';
        btn.textContent = '切换到' + animOutfit + '查看动作';
        btn.onclick = () => ctx.setOutfit(animOutfit);
        body.querySelector('.guide').append(btn);
      }
      return;
    }
    const frameNote = keys.length
      ? `动作段摘要 ${keys.length} 段 · ${hit.meta ? matchNote(hit.how, '动作逐帧') : '逐帧读数未登记（下表为动作段摘要）'}`
      : matchNote(hit.how, '动作逐帧');
    $('animAsset').textContent = `gate ${agate ?? '—'}mm（${a?.gate_mm ? '指针件 身高×0.9%' : '缺省'}）｜ `
      + `归属 ${summaryOutfit || '未登记'}${animOutfit && hit.meta?.outfit_inferred ? '（推定）' : ''} ｜ ${frameNote}`;
    body.innerHTML =
      (keys.length ? `<table class="pt" style="max-width:560px"><tr><th scope="col">动作段</th><th scope="col" title="anim_probe 的采样帧数（约 25%），不是原片总帧">采样帧</th><th scope="col">最坏 mm</th><th scope="col" title="原片帧号，不是采样序号">最坏帧</th><th scope="col">vs gate</th></tr>
        ${keys.map(k => `<tr><td>${esc(k)}</td><td>${anim[k].frames ?? '—'}</td>
          <td style="color:${sevCss(anim[k].max_mm, agate)}">${anim[k].max_mm}</td>
          <td>${esc(anim[k].worst_frame ?? '—')}</td>
          <td>${agate ? (anim[k].max_mm / agate).toFixed(1) + '×' : '—'}</td></tr>`).join('')}</table>
        <div style="color:var(--dim); font-size:11px; margin-top:4px">gate = ${agate}mm（${a?.gate_mm ? '本资产指针件 身高×0.9%，status_scan 从探针带出' : '缺省——本件无 deform 探针读数'}）；段数按指针 asset.json 现读——003 §S4 同规则<br>
          「采样帧」是 anim_probe 的采样帧数（约 25% 采样），「最坏帧」是原片帧号；两者序号不可直接比较。</div>`
        : `<div class="guide">该资产 ${a?.files?.glb?.exists ? '尚无 anim_probe 读数' : '还没有指针 GLB'}。
           ${a?.files?.glb?.exists ? '' : '先走 S2 绑定出库：'}<code>python _rigcheck\\run.py deliver --asset … --poses</code><br>
           出库后动画验收：<code>blender -b --python _rigcheck\\anim_probe.py</code>（打 FK 键前先设 IK_FK=1.0，死路表）
           <div class="anim-skeleton" aria-hidden="true"><i></i><i></i><i></i></div>
           <div class="anim-skeleton-cap">读数到位后，这里按动作段出卡（帧数 · 最坏 mm · 点开 3D 逐帧）</div></div>`) +
      (ads.length ? `<div style="margin-top:10px">${ads.map(m =>
        `<button class="adb chipbtn" data-f="${esc(m.file)}" data-testid="vw-anim-card" data-file="${esc(m.file)}">
          查看逐帧 · ${esc(m.name)}（${m.poses || '?'}帧 · 最坏 <b style="color:${sevCss(m.sev_max, m.gate_mm || agate)}">${m.sev_max ?? '?'}</b>mm · ${m.kb}KB）</button>`).join('')}
        <div style="color:var(--dim); font-size:11px">${esc(matchNote(hit.how, '动作逐帧'))} · 点开 = 在本页就地 3D 逐帧看撕裂位置与骨归因（506），可拖动旋转、点姿态切换</div></div>`
        : `<div style="color:var(--dim); font-size:11px; margin-top:8px">${esc(matchNote(hit.how, '动作逐帧'))}。要 3D 复核撕裂：
          台账→进门分析→「出动作 defect 数据」。</div>`);
    body.querySelectorAll('.adb').forEach(b => b.onclick = () => openAnim3D(b.dataset.f, dir));
  };
}
