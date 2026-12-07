/* 素材页：九类参考图槽位、权威/推测分层、晋升；只认顶栏当前服装。 */
import { esc } from './util.js';
import { ROLE_LABEL, REF_ORDER } from './configs.js';
import { cachedJson, cacheAge, cacheDel } from './cache.js';

export function createRefImgPane(ctx) {
  const { $, getAsset, getOutfit, paintStamp, vlog, refreshStat } = ctx;
  let seq0 = 0;

  async function renderRefImg() {
    const seq = ++seq0;
    const asset = getAsset();
    const dir = asset?.dir || $('gasset').value;
    const nowDir = () => getAsset()?.dir || $('gasset').value || '';
    const isCurrent = () => seq === seq0 && dir === nowDir();
    const hdr = t => $('refimgAsset').textContent = t;
    hdr(!dir || dir.startsWith('—') ? '未选资产（顶栏选一个）' : '参考图读数');
    const grid = $('refimgGrid');
    if (!dir || dir.startsWith('—')) { grid.innerHTML = '<div class="irep">先在顶栏选择资产，或在下方直接新建一件（S0 脚手架）。</div>'; return; }
    const g = await cachedJson('refimgs', dir, '/api/refimgs?dir=' + encodeURIComponent(dir));
    if (!isCurrent()) return;
    const age = cacheAge('refimgs', dir);
    if (age) paintStamp(age);   // 时点进底栏 badge；页内 stamp 已隐藏（资产名 = 顶栏单一事实源）
    if (!g) { grid.innerHTML = '<div class="irep">⚠ 参考图接口不可达。</div>'; return; }
    if (g.error) { grid.innerHTML = `<div class="irep">⚠ 参考图接口失败：${esc(g.error)}</div>`; return; }
    if (!g.auth) { grid.innerHTML = '<div class="irep">⚠ 参考图接口返回空数据；检查资产目录是否还在。</div>'; return; }
    const outfits = Object.keys(g.auth);
    // 参考图只认顶栏当前服装，不再自己猜。
    const active = getOutfit() || null;
    const a = active ? (g.auth[active] || {}) : {};
    const orphan = active && outfits.length && !g.auth[active]
      ? `<div class="ref-stale">⚠ 当前服装「${esc(active)}」在 asset.json.refs 暂无权威登记；下面只显示按目录归属的推测图，不会自动切到别套。</div>` : '';
    const item = (it, role, promote, outfitTag) =>
      `<figure class="ref-figure">
        <img src="${it.rel ? `/api/thumb?dir=${encodeURIComponent(dir)}&rel=${encodeURIComponent(it.rel)}&w=480` : it.url}"
          data-full="${esc(it.url)}" alt="${esc(it.name)}" loading="lazy" decoding="async"
          onerror="if(!this.dataset.fb){this.dataset.fb='1';this.src=this.dataset.full}else{this.style.borderColor='#e5484d'}">
        <figcaption>
          <span title="${esc(it.rel)}">${esc(it.name)}</span>
          ${promote ? `<button class="chipbtn" data-promote="${esc(it.rel)}" data-role="${esc(role)}" data-outfit="${esc(outfitTag || '')}"
            title="晋升为权威登记">晋升</button>` : ''}
        </figcaption></figure>`;
    const slot = (role) => {
      const [label, hint] = ROLE_LABEL[role];
      const aArr = a[role] || [];
      const multi = !!g.has_outfits;
      const gu = g.guess ? (g.guess[role] || []).filter(it =>
        it.outfit === active || (!it.outfit && !multi)) : [];
      const aHtml = aArr.map(it => item(it, role, false)).join('');
      const gHtml = gu.map(it => item(it, role, true, active)).join('');
      const missing = !aArr.length && !gu.length;
      return `<div class="ref-slot${missing ? ' missing' : ''}">
        <div class="ref-slot-head"><span>${label}</span><span class="${aArr.length ? 'ok' : (gu.length ? 'guess' : '')}">${aArr.length ? `权威 ${aArr.length}` : gu.length ? `推测 ${gu.length}` : '缺失'}</span></div>
        <div class="ref-figures">${aHtml}${gHtml}${missing ? `<div class="ref-empty">${hint}</div>` : ''}</div>
      </div>`;
    };
    const covered = new Set();
    const covOutfits = (g.has_outfits ? g.auth : ((g.auth['默认']||{}) ? g.auth : {}));
    for (const o of Object.keys(covOutfits)) for (const r of REF_ORDER)
      for (const it of (covOutfits[o][r]||[])) covered.add(it.rel);
    const topList = {};
    if (g.top) for (const r of Object.keys(g.top)) topList[r] = (g.top[r]||[]).filter(it => !covered.has(it.rel));
    const top = Object.values(topList).some(v => v && v.length) ?
      `<div class="ref-top">
         <div class="ref-top-title">主服装指针（顶层 refs${g.has_outfits ? '，overlay 用它做轮廓对照底' : ''}）</div>
         <div class="ref-figures">${REF_ORDER.map(r => (topList[r]||[]).map(it => item(it, r, false)).join('')).join('')}</div>
       </div>` : '';
    const stale = (g.stale || []).length ?
      `<div class="ref-stale">⚠ 权威登记路径失效 ${g.stale.length} 处（真图会掉进推测层）：` +
        g.stale.map(s => `${esc(s.outfit)}/${esc(s.role)} → ${esc(s.rel)}`).join('；') + `</div>` : '';
    grid.innerHTML =
      `${orphan}${stale}${top}` +
      `<div class="ref-slots">${REF_ORDER.map(slot).join('')}</div>` +
      `<div class="ref-legend">
        权威 = <b style="color:var(--green)">asset.json.refs${g.has_outfits ? '.outfits.&lt;服装&gt;' : ''}</b> · 推测 = <b style="color:#7dd3fc">文件名启发式</b>（点「晋升」登记）·
        ${g.has_asset_json ? '该资产已有 asset.json' : '<span class="warn">该资产无 asset.json（推测图晋升只拷图，需先绑定出库建 asset.json 再落 refs）</span>'}</div>`;
    grid.querySelectorAll('[data-promote]').forEach(b => b.onclick = () => {
      if (!isCurrent()) return;   // 旧网格里的按钮不能在已切资产后登记到当前页
      promoteRef(dir, b.dataset.role, b.dataset.promote, b, b.dataset.outfit);
    });
  }

  const promoteRef = async (dir, role, rel, btn, outfit) => {
    const out = $('anaout');
    if (out) { out.style.display = 'block'; out.textContent = '登记中：' + rel + (outfit ? ' → ' + dir + '/' + outfit + '/参考图/' : ' → ' + dir + '/参考图/'); }
    const r = await fetch('/api/ref-art', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ dir, role, rel, outfit: outfit || '' }) }).then(x => x.json()).catch(e => ({ error: String(e) }));
    if (out) out.textContent = (r.ok ? '✓ ' : '⚠ ') + (r.note || r.error || r.rel
      || (r.ok ? '(后端未回 note)' : '(后端未回错误说明——看 serve 日志)'));
    if (!r.ok) vlog('ref-art', false, r.error || 'registered=false');
    cacheDel('refimgs', dir);
    await renderRefImg();
    if (r.ok) await refreshStat?.();
  };

  return renderRefImg;
}
