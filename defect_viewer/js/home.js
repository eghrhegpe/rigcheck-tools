/* 概览页：当前资产的状态、关键读数、预算、已知限制与下一步。 */
import { esc, RENDER_ROLE, renderOf, imgTag, statusClass, statusLabel,
  deformOver, deformPeak, overLinePoses, flagsBy, flagLevel, groupFlags } from './util.js';
import { matchNote } from './configs.js';
import { stageLanes, stageLabel } from './stage_lanes.js';
import { renderPoseEvidence } from './pose_evidence.js';

export function createHomePane(ctx) {
  const { $, getAsset, getOutfit, getTab, matchAssetDefect, assetVisual,
    assetBudgetHtml, showPane, gotoDefect, togglePanel, setPageTab } = ctx;

  return function renderHome() {
    const body = $('homeBody');
    if (!body) return;
    const curAsset = getAsset();
    const curOutfit = getOutfit();
    if (!curAsset) {
      const status = ctx.getStatus();
      if (!status || status.status_boot) {
        body.innerHTML = status
          ? '<div class="empty-state" role="status">正在生成资产列表，完成后自动更新…</div>'
          : '<div class="empty-state err" role="alert"><strong>无法读取资产库</strong><p>查看器服务没有返回有效的资产列表。请检查 /api/status，或用 _rigcheck/serve.cmd 启动服务。</p><button class="chipbtn" id="homeRetry">重新连接</button></div>';
        if (!status) $('homeRetry').onclick = () => location.reload();
        return;
      }
      const empty = !status.assets.length;
      // ASCII 球空态（借 wem-mv ascii.js 的亮度→字符密度 ramp，静态单帧 + CSS 呼吸，零定时器）
      const RAMP = ' .:o0#';
      const SPHERE = 17;
      const grid = [];
      for (let y = 0; y < SPHERE; y++) {
        let row = '';
        for (let x = 0; x < SPHERE * 2; x++) {
          // 归一坐标：球心在中间，x 压 2:1 补偿字符宽高比
          const nx = (x - SPHERE) / SPHERE, ny = (y - (SPHERE - 1) / 2) / ((SPHERE - 1) / 2);
          const d = nx * nx + ny * ny;
          if (d > 1) { row += ' '; continue; }
          const z = Math.sqrt(1 - d);                          // 球面深度 0..1
          // 简单平行光（左上），加两条经线纬线做 graticule
          const lon = Math.atan2(nx, z), lat = Math.asin(ny);
          const line = Math.abs(Math.sin(lon * 4)) < 0.08 || Math.abs(Math.sin(lat * 5)) < 0.06;
          const lum = 0.25 + 0.75 * (z * 0.7 + (nx + ny) * -0.15) + (line ? 0.25 : 0);
          row += RAMP[Math.max(1, Math.min(RAMP.length - 1, Math.round(lum * (RAMP.length - 1))))];
        }
        grid.push(row);
      }
      body.innerHTML = `<div class="home-hero">
        <div class="hero-visual"><pre class="ascii-sphere" aria-hidden="true">${grid.join('\n')}</pre>
          <div class="hero-placeholder"><strong>${empty ? '资产库为空' : '还没有选择资产'}</strong>${empty ? '从新建资产开始登记素材。' : '从资产库选择角色，开始阶段检查。'}</div></div>
        <div class="hero-info">
          <div class="hero-status panel-card"><div><div class="big">资产工作台</div><div class="sub">已登记 ${status.assets.length} 件资产</div></div></div>
          <div class="home-actions">
            <button class="${empty ? 'primary' : ''}" id="homeNew">＋ 新建资产（S0 脚手架）</button>
            <button class="primary" id="homeOpenDrawer" ${empty ? 'hidden' : ''}>打开资产库</button>
          </div>
        </div></div>`;
      $('homeOpenDrawer').onclick = () => togglePanel('library');
      $('homeNew').onclick = () => {
        window.__pendingNewForm = true;
        showPane('refimg');
        setPageTab('new');
      };
      return;
    }
    const a = curAsset;
    const matBadge = (a.material && !a.status)
      ? `<span class="status-badge mat" title="${esc(a.material.reason || '已标素材（不走验收）')} · 摘标记：run.py material --asset … --remove">素材</span>` : '';
    const ds = a.deform_summary || {};
    const anim = a.anim_summary || {};
    const clips = Object.keys(anim);
    const worstAnim = clips.length ? Math.max(...clips.map(k => anim[k].max_mm ?? 0)) : null;
    const hit = matchAssetDefect(a, 'defect_');
    const visual = assetVisual(a);
    const chosen = (a.outfits || []).find(o => o.name === curOutfit && o.has_art);
    const basisUrl = chosen?.url || null;
    const basis = renderOf(a, RENDER_ROLE.basis);
    const basisTag = basisUrl
      ? `<div class="hero-basis" title="${esc(curOutfit)} · 设计基准">
          <img src="${encodeURI(basisUrl)}" alt="${esc(a.dir)} ${esc(curOutfit)} 设计基准" onerror="this.parentElement.style.display='none'"><span>${esc(curOutfit)} · 设计基准</span></div>`
      : basis ? `<div class="hero-basis" title="${esc(basis.label)}">
        ${imgTag(basis, a.dir + ' 设计基准')}<span>设计基准</span></div>`
      : (a.art ? `<div class="hero-basis" title="已登记基准立绘">
          <img src="${a.art}" alt="${esc(a.dir)} 设计基准" onerror="this.parentElement.style.display='none'"><span>设计基准</span></div>` : '');
    const limits = a.known_limits || [];
    // 取值逻辑在 js/stage_lanes.js（纯函数，单测钉住）：G 生成侧 + 台账 S·U 两车道。
    const { led } = stageLanes(a);
    const stageTxt = stageLabel(a);
    const gateMap = a.gate_checks || {};
    const gateEntries = Object.entries(gateMap).filter(([, v]) => v && v !== '—');
    const failGate = gateEntries.find(([, v]) => /FAIL|BLOCKED/i.test(String(v)));
    const gateV = failGate ? `${failGate[0]} ${failGate[1]}`
      : (a.gate_verdict && a.gate_verdict !== '—' ? String(a.gate_verdict) : '');
    const gateColor = failGate ? 'red' : (gateV === 'PASS' ? 'green' : 'amber');
    const gateFind = ((a.glb_gate_brief || {}).findings || []).filter(f => f.level !== 'INFO').length;
    const gateCell = gateV
      ? `<span style="color:var(--${gateColor})">${failGate ? '闸门' : '结构闸门'} ${esc(gateV)}</span>`
      : (a.files?.glb?.exists ? '<span class="warn">结构闸门未固化</span>' : '<span class="warn">缺指针 GLB</span>');
    const extraGates = gateEntries.filter(([k]) => k !== 'glb_gate');
    const gateNote = extraGates.length ? ` · ${extraGates.map(([k, v]) => `${k} ${v}`).join(' · ')}` : '';
    const ov = deformOver(ds);
    const pk = deformPeak(ds), olp = overLinePoses(ds);
    const hflags = [...flagsBy(a, 'red'), ...flagsBy(a, 'yellow')];
    // 归属按实际解析到的 path 算（rigcheck-dist/<asset>/<outfit>/…），不能按 raw 声明路径算。
    const outfitOfGlbRef = ref => {
      const ps = String(ref || '').replace(/\\/g, '/').split('/');
      return (ps[0] === 'rigcheck-dist' ? ps[2] : ps[1]) || '';
    };
    const glbMeta = a.files?.glb || {};
    const pointerOutfit = outfitOfGlbRef(glbMeta.path || glbMeta.raw);
    const rawPointerOutfit = outfitOfGlbRef(glbMeta.raw);
    const pointerOff = !!(curOutfit && pointerOutfit && pointerOutfit !== curOutfit);
    const stale = glbMeta.stale === 'content_changed';
    const canSwitch = pointerOff && (a.outfits || []).some(o => o.name === pointerOutfit);
    const pointerResolved = glbMeta.resolved_by && glbMeta.path && glbMeta.raw && glbMeta.path !== glbMeta.raw
      ? `<div class="guide info">指针声明的「${esc(rawPointerOutfit || '未知')}」路径不存在，已按${esc(glbMeta.resolved_by)}改用「${esc(pointerOutfit || '未知')}」的同名件；读数归属按实际路径算。</div>` : '';
    body.innerHTML = `<div class="home-hero">
      <div class="hero-visual">${visual || '<div class="hero-placeholder"><strong>暂无 3D 分色或立绘</strong>可进入「变体」页渲染分色图，或「素材」页登记立绘。</div>'}
        ${basisTag}
        <div class="hero-caption"><div><h2>${esc(a.dir)}</h2><p>${a.files?.glb?.exists ? `指针 GLB · ${a.files.glb.mb}MB` : '指针 GLB 缺失'} · ${a.tri ? a.tri.toLocaleString() + ' tri' : '面数未知'}</p></div>
        ${matBadge || `<span class="status-badge ${statusClass(a.status)}">${statusLabel(a.status)}</span>`}</div>
      </div>
      <div class="hero-info">
        <div class="hero-status panel-card"><div><div class="big">${stageTxt ? esc(stageTxt) + ' · ' : ''}${matBadge ? '素材（不走验收）' : statusLabel(a.status)}</div><div class="sub">${led ? `台账 ${esc(led)} · ` : ''}${a.gate_mm ? `gate ${a.gate_mm}mm（身高 × 0.9%）` : '暂无 gate 读数'}${hit.meta && !pointerOff && !stale ? ` · ${matchNote(hit.how)}` : ''}</div></div></div>
        ${pointerOff ? `<div class="guide scope-warning" data-testid="vw-home-pointer-outfit">
          当前查看「${esc(curOutfit)}」，检测件属于「${esc(pointerOutfit)}」。
          ${canSwitch ? `<button class="chipbtn" id="homeSwitch">切换到${esc(pointerOutfit)}</button>` : `该服装未登记。<button class="chipbtn" id="homeSource">查看数据源</button>`}</div>` : ''}
        ${pointerResolved}
        ${stale && !pointerOff ? '<div class="guide scope-warning">模型内容已变，读数过期，请复测后再判读。</div>' : ''}
        ${pointerOff ? `<details class="scope-metrics"><summary>查看${esc(pointerOutfit)}的历史读数${stale ? '（已过期）' : ''}</summary>` : ''}
        <div class="home-metrics">
          <div class="home-metric"><span>形变峰值${pk && !pk.full ? '<small style="font-size:10px;color:var(--dim)"> worst0</small>' : ''}</span><strong>${pk ? pk.mm + '<small style="font-size:10px;color:var(--dim)"> mm</small>' : '—'}</strong></div>
          <div class="home-metric"><span>超线边${ov && !ov.total ? '<small style="font-size:10px;color:var(--dim)"> 最坏5姿态</small>' : ''}</span><strong>${ov ? ov.n.toLocaleString() : '—'}</strong></div>
          <div class="home-metric"><span>超线姿态</span><strong>${olp ? olp.n + '<small style="font-size:10px;color:var(--dim)"> /' + olp.m + '（' + olp.pct + '%）</small>' : '—'}</strong></div>
          <div class="home-metric"><span>动作最坏</span><strong>${worstAnim != null ? worstAnim.toFixed(1) + '<small style="font-size:10px;color:var(--dim)"> mm</small>' : '—'}</strong></div>
        </div>
        ${pointerOff ? '</details>' : ''}
        ${hflags.length ? `<div class="aflags" data-testid="vw-asset-flag-row" role="list">` + groupFlags(hflags).map(g => {
          const icon = g.level === 'red' ? '■' : g.level === 'info' ? '○' : '▲';
          const tip = g.n > 1 ? g.msgs.map((m, i) => `${i + 1}. ${m}`).join('\n') : (g.msgs[0] || '');
          return `<span role="listitem" class="flag ${g.level}" title="${esc(tip)}">${icon} ${esc(g.code)}${g.n > 1 ? ` <b>×${g.n}</b>` : ''}</span>`;
        }).join('') + `</div>` : ''}
        <div class="home-actions">
          <button id="homeRef">查看素材</button>
          <button class="primary" id="homeDefect">${hit.meta ? '查看形变定位' : '查看阶段状态'}</button>
        </div>
      </div>
    </div>
    <div class="home-lower">
      <div class="panel-card" style="padding:16px;">
        <div class="section-title"><h3>读数摘要${pointerOff ? ' · ' + esc(pointerOutfit) : ''}${stale ? ' · 已过期' : ''}</h3><span>交付件预算 · 峰值与超线边成对读</span></div>
        ${assetBudgetHtml()}
        <table class="pt"><thead><tr><th scope="col">检查</th><th scope="col">结果</th><th scope="col">说明</th></tr></thead><tbody>
          <tr><td>结构 / 绑定</td><td>${gateCell}</td><td>${a.joints ? a.joints + ' joints' : '骨数未知'}${gateNote}${gateFind ? ` · glb_gate ${gateFind} 项` : ''}</td></tr>
          <tr><td>形变峰值</td><td>${pk ? pk.mm + ' mm' : '—'}</td><td>${pk ? esc(pk.bone) + (pk.full ? '' : '（worst 首条，未取全量）') : '暂无探针读数'}${olp ? ` · ${olp.n}/${olp.m} 姿态超线` : ''}</td></tr>
          <tr><td>撕边最多</td><td>${ds.worst_mm != null ? ds.worst_mm + ' mm' : '—'}</td><td>${ds.worst_bone ? esc(ds.worst_bone) + ` · 超线边 ${ov ? ov.n.toLocaleString() : '—'}` : '—'}</td></tr>
          <tr><td>动作</td><td>${worstAnim != null ? worstAnim.toFixed(1) + ' mm' : '—'}</td><td>${clips.length} 个动作段</td></tr>
          <tr><td>读数新鲜度</td><td>${(()=>{const g=a.files?.glb||{};return g.stale==='content_changed'
              ? '<span class="warn">内容已变（读数过期）</span>' : g.stale==='copy_only'
              ? (g.stale_baseline==='freeze' ? '<span style="color:var(--green)">仅拷贝，指纹一致</span>'
                : '<span class="warn">仅比对备份清单</span>') : g.exists ? '—' : '<span class="warn">缺件</span>';})()}</td><td>${(()=>{const g=a.files?.glb||{};
              return g.freeze_sha ? `冻结指纹 ${esc(g.freeze_sha.slice(0,8))}（${esc(g.sha_src||'freeze')}）` : 'asset.json 无冻结指纹，判据靠 backup_manifest';})()}</td></tr>
          <tr><td>UV / 贴图</td><td>${getTab() === 'uv' ? '查看 UV 页' : '按需检查'}</td><td>岛数与 texel 密度以 uv_peek 为准</td></tr>
        </tbody></table>
      </div>
      <div class="panel-card" style="padding:16px;">
        <div class="section-title"><h3>已知限制</h3><span>${limits.length} 条</span></div>
        <div class="limit-list">${limits.length ? limits.slice(0, 4).map(l => `<div class="limit-item">${esc(l)}</div>`).join('') : '<div style="color:var(--dim);font-size:12px;">asset.json 未登记 known_limits。</div>'}</div>
      </div>
    </div>`;
    if (a.pose_evidence && typeof a.pose_evidence === 'object') {
      const host = document.createElement('div');
      host.className = 'home-pose-evidence';
      body.append(host);
      renderPoseEvidence(host, a.pose_evidence, {
        assetId: a.asset_id || '', assetDir: a.dir || '',
        versions: {blend: a.files?.blend?.freeze_sha || '', glb: a.files?.glb?.freeze_sha || ''},
        geoHash: a.geo_hash || '',
        onLocate: (row, i) => ctx.locatePoseEvidence?.(a.pose_evidence, row, i),
      });
    }
    if (pointerOff && !canSwitch) $('homeSource').onclick = ctx.openSources;
    if (canSwitch) $('homeSwitch').onclick = () => ctx.setOutfit(pointerOutfit);
    $('homeRef').onclick = () => showPane('refimg');
    $('homeDefect').onclick = () => hit.meta ? gotoDefect(hit.meta.file, a.dir) : showPane('ledger');
  };
}
