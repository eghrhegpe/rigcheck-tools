// defect_viewer 贴图材质页域（拆分第七批，2026-12-03）——从 app.js 原样外提，行为零改动。
// 准入线（docs/169）：不直接读 app.js 顶层可变状态。顶层 let（curAsset）经 createTexturePane(ctx)
// 注入的 getter 读；app 局部函数（noAsset/hdrAge/vlog/$）同走 ctx。纯表/阈值 import configs。
// 域内闭环：选中态（_texSel/_texManual）随工厂闭包，不外泄。
import { esc } from './util.js';
import { scopeRows, scopeNote } from './outfit_scope.js';
import { cacheGet, cacheSet, cacheDel } from './cache.js';
import { TEX_Q, TEX_CODE_CLASS, texDispose, TEX_REV, glbStemOf } from './configs.js';

export function createTexturePane(ctx) {
  const { $, noAsset, hdrAge, vlog } = ctx;
  let _texSel = 0, _texManual = null;   // _texManual={dir,stem}：手动选中后不被自动退档弹回（同 _uvManual，195 修过的坑）
  let _texScopeOutfit = null;          // 12-04：换服装清选中态，不把别套的贴图读数带进来
  // 贴图页读数指纹：值不手抄——TEX_REV 由 readout_contract.js 从 glb_texture_peek.py 生成（同 UV_REV）。
  const TEX_REV_EXPECT = TEX_REV;

  async function renderTexturePane() {
    const curAsset = ctx.curAsset();
    const dir = curAsset?.dir;
    $('texAsset').textContent = dir ? '读数拉取中…' : '未选资产';
    const body = $('texBody');
    if (!dir) return noAsset(body, 'texAsset');
    if (!cacheGet('texture', dir)) cacheSet('texture', dir, fetch('/api/texture?dir=' + encodeURIComponent(dir))
      .then(r => r.json())
      .catch(e => { vlog('texture ' + dir, false, e); cacheDel('texture', dir); return { error: '接口不可达' }; })
      .then(v => { cacheSet('texture', dir, v); return v; }));
    const tex = await cacheGet('texture', dir);
    hdrAge('texAsset', dir, 'texture', dir);
    if (tex.error) { body.innerHTML = `<div class="irep">⚠ ${tex.error}</div>`; return; }
    const outfit = ctx.curOutfit ? ctx.curOutfit() || '' : '';
    if (_texScopeOutfit !== outfit) { _texSel = 0; _texManual = null; _texScopeOutfit = outfit; }
    const sc = scopeRows(tex.reports || [], outfit);
    const rs = sc.rows;
    const hiddenNote = scopeNote(sc.hidden, '贴图读数', outfit, 'vw-tex-hidden');
    if (!rs.length) {
      body.innerHTML = `${hiddenNote}<div class="guide"><span class="uv-stage-tag st-g2" data-testid="vw-uv-stage-g2">S5 贴图 · 结构读数</span>
      当前服装「${esc(outfit || '未选')}」尚无贴图结构读数。出读数：<br>
      <code>python _rigcheck\\glb_texture_peek.py &lt;指针 glb&gt; --json reports/texture/${dir}/&lt;名&gt;_tex.json</code><br>
      或 <code>run.py texture &lt;glb&gt;</code>（控制台看判读）。零贴图灰模件属正常态（docs/210 §六）。<br>
      <span style="color:var(--dim)">S5 贴图不以 UV 为前置：整模先走 S3.5 UV；拆分件可直接出贴图，不展 UV（docs/730）。</span></div>`;
      return;
    }
    // 选中件：优先「指针 GLB 同名」，落空退第一份；表行可点选切换（同 UV 页 _uvManual 口径）。
    const want = (glbStemOf(curAsset) || '').toLowerCase();
    const stemOf = x => (x.file || '').split('/').pop().replace(/\.glb$/i, '').toLowerCase();
    const isPtr = x => !!want && stemOf(x) === want;
    if (_texManual && _texManual.dir !== dir) _texManual = null;
    if (_texManual) {
      const mi = rs.findIndex(x => stemOf(x) === _texManual.stem);
      if (mi >= 0) _texSel = mi;
    } else if (_texSel >= rs.length || (want && !isPtr(rs[_texSel]))) {
      const i = want ? rs.findIndex(isPtr) : -1;
      _texSel = i >= 0 ? i : 0;
    }
    const r = rs[_texSel];
    const ptrRow = rs.find(isPtr);
    const switched = want && !isPtr(r) && !!ptrRow;
    const revBad = !!TEX_REV_EXPECT && (r.rev || '') !== TEX_REV_EXPECT;
    const num = (k, v, unit) => `<span class="k">${k}</span> <span class="v">${v ?? '—'}${unit || ''}</span>`;

    // 两问块：① 槽位（PBR 槽位齐不齐 + 外链闭合）② 成本（材质数/尺寸/2的幂/显存）。
    const slotRow = (label, s) => s?.present
      ? `<span class="tex-slot on" title="${esc(s.desc)}">✓ ${label}${s.external ? ' ⚠外链' : ''}</span>`
      : `<span class="tex-slot off" title="${esc(s?.desc || '')}">— ${label}</span>`;
    const blocks = TEX_Q.map(q => {
      const nums = q.key === 'slots'
        ? num('材质', r.n_materials) + num('贴图', r.n_textures) + num('外链未 pack', r.external_images)
        : num('材质数(≈draw call)', r.n_materials)
          + num('尺寸', (r.unique_sizes || []).map(u => `${u.w}×${u.h}${u.pot ? '✓' : '⚠'}`).join(' ') || '无')
          + num('总 texel', r.total_texels == null ? '—' : (r.total_texels / 1e6).toFixed(1), r.total_texels == null ? '' : 'M')
          + num('显存(RGBA8)', r.vram_mb, ' MB')
          + num('2 的幂', r.pot_ok == null ? '—' : (r.pot_ok ? '✓' : '⚠'));
      // 逐材质槽位明细（只在①块展示）
      const detail = q.key === 'slots'
        ? (r.materials || []).map(m => `<div class="tex-mat"><b>${esc(m.name)}</b> `
            + ['baseColor', 'metalRough', 'normal', 'emissive', 'occlusion'].map(k => slotRow(k, m.slots[k])).join(' ')
            + `</div>`).join('')
        : '';
      const cls = TEX_CODE_CLASS[r.verdict] || 'warn';
      return `<section class="uv-q ${cls}" data-testid="${q.testid}">
      <h4>${q.title}<span class="uv-stage-tag st-g2"${q.key === 'slots' ? ' data-testid="vw-uv-stage-g2"' : ''}>G2 贴图生成 · 结构读数</span></h4>
      <p class="uv-q-ask">${q.ask}</p>
      <p class="uv-q-ans"><b class="code ${cls}">${esc(r.verdict || '—')}</b></p>
      <p class="uv-q-num">${nums}</p>
      ${detail}
    </section>`;
    }).join('');

    body.innerHTML =
      `${hiddenNote}
    <div class="uv-verdict" data-testid="vw-tex-verdict">
      <b>贴图/材质结构</b>
      <span class="uv-chip ${TEX_CODE_CLASS[r.verdict] || 'warn'}">${esc(r.verdict || '—')}</span>
      <span class="uv-src">${esc(r.file || '')}${revBad ? ' <span class="warn">⚠ rev 不符（旧判据）</span>' : ''}</span>
    </div>
    ${switched ? `<div class="irep">指针件无贴图或无读数，已切到 <code>${esc(stemOf(r))}</code>；点下表可回指针件。</div>` : ''}
    <div class="uv-qs">${blocks}</div>
    <p class="uv-q-do">下一步：${esc(texDispose(r.verdict))}</p>
    <div class="uv-tbl-wrap"><table class="uv-tbl" data-testid="vw-tex-table"><tbody>` +
      rs.map((x, i) => {
        const cc = TEX_CODE_CLASS[x.verdict] || 'warn';
        return `<tr data-testid="vw-tex-row" data-i="${i}" class="${i === _texSel ? 'on' : ''}" tabindex="0"
                aria-label="切换到读数 ${esc(stemOf(x))}">
        <td><code>${esc(stemOf(x))}</code></td>
        <td>材质 ${x.n_materials} · 贴图 ${x.n_textures}${x.external_images ? ' · <span class="warn">外链 ' + x.external_images + '</span>' : ''}</td>
        <td class="code ${cc}">${esc(x.verdict || '—')}</td></tr>`;
      }).join('') +
      `</tbody></table></div>`;

    // 绑表行点击/Enter 切换（同 UV 页 _texManual 锁定口径）
    body.querySelectorAll('tr[data-testid="vw-tex-row"]').forEach(tr => {
      const pick = () => { _texSel = +tr.dataset.i; _texManual = { dir, stem: stemOf(rs[_texSel]) }; renderTexturePane(); };
      tr.onclick = pick;
      tr.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); pick(); } };
    });
  }

  return { renderTexturePane };
}
