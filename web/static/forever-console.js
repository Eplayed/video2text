/* forever-console.js — 魔兽无限数据控制台（MacBook :15801）
 * 架构：Windows 生产端(192.168.0.104:8830) 采集生产 + MacBook 本机高速可视化只读浏览 + 一键远程刷新/同步。
 */
(function () {
  'use strict';

  const CLASS_LIST = [
    { id: '', cn: '全职业', color: '#2f2e2b' },
    { id: 'warrior', cn: '战士', color: '#C69B6D' },
    { id: 'paladin', cn: '圣骑士', color: '#F48CBA' },
    { id: 'hunter', cn: '猎人', color: '#AAD372' },
    { id: 'rogue', cn: '潜行者', color: '#FFF468' },
    { id: 'priest', cn: '牧师', color: '#94A3B8' },
    { id: 'shaman', cn: '萨满祭司', color: '#0070DD' },
    { id: 'mage', cn: '法师', color: '#3FC7EB' },
    { id: 'warlock', cn: '术士', color: '#8788EE' },
    { id: 'druid', cn: '德鲁伊', color: '#FF7C0A' },
  ];
  const CLASS_COLOR = Object.fromEntries(CLASS_LIST.map(c => [c.id, c.color]));

  const QUALITY_COLOR = {
    poor: '#9d9d9d', common: '#44403c', uncommon: '#15803d',
    rare: '#0369a1', epic: '#7e22ce', legendary: '#c2410c',
    0: '#9d9d9d', 1: '#44403c', 2: '#15803d', 3: '#0369a1', 4: '#7e22ce', 5: '#c2410c',
  };

  const BROWSE_TABS = [
    { id: 'items', label: '物品名录', hasCls: false },
    { id: 'bis60', label: '60级团前BiS', hasCls: true },
    { id: 'raid_t1', label: '海加尔T1套', hasCls: true },
    { id: 'bis30', label: '30级配装', hasCls: true },
    { id: 'dungeons', label: '38座副本', hasCls: false },
    { id: 'quests', label: '副本任务', hasCls: false },
    { id: 'census', label: '人口普查（双源）', hasCls: false },
    { id: 'macros', label: '宏命令', hasCls: true },
    { id: 'spells', label: '技能书', hasCls: true },
  ];

  const state = {
    loaded: false,
    status: null,
    tab: 'items',
    q: '',
    cls: '',
    offset: 0,
    limit: 24,
    activeJobId: null,
    pollTimer: null,
  };

  function h(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function num(n) {
    if (n === null || n === undefined || n === '') return '—';
    return Number(n).toLocaleString();
  }

  function qColor(q) {
    return QUALITY_COLOR[String(q || '').toLowerCase()] || '#232220';
  }

  function levelBadge(level, age) {
    if (level === 'fresh') return `<span class="fc-badge ok">新鲜${age != null ? ' · ' + age + '天' : ''}</span>`;
    if (level === 'warm') return `<span class="fc-badge warm">偏旧${age != null ? ' · ' + age + '天' : ''}</span>`;
    if (level === 'stale') return `<span class="fc-badge stale">需更新${age != null ? ' · ' + age + '天' : ''}</span>`;
    return `<span class="fc-badge na">待采集</span>`;
  }

  function injectStyles() {
    if (document.getElementById('fc-styles')) return;
    const style = document.createElement('style');
    style.id = 'fc-styles';
    style.textContent = `
      .fc-wrap{display:flex;flex-direction:column;gap:16px}
      .fc-banner{background:var(--surface-card);border:1px solid var(--border);border-radius:var(--radius-card);padding:16px 20px;box-shadow:var(--shadow-card);display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:12px}
      .fc-status-row{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
      .fc-pill{display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border-radius:999px;font-size:12px;font-weight:700}
      .fc-pill.online{background:#e7f6ec;color:#166534;border:1px solid #bbf7d0}
      .fc-pill.offline{background:#fef2f2;color:#991b1b;border:1px solid #fecaca}
      .fc-pill.meta{background:var(--surface-nested);color:var(--text-secondary);border:1px solid var(--border);font-weight:600}
      .fc-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
      .fc-job{background:#1d1b19;color:#efe9dc;border-radius:12px;padding:12px 16px;font-size:12.5px}
      .fc-job-head{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:8px}
      .fc-job-log{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:11.5px;line-height:1.5;max-height:140px;overflow:auto;white-space:pre-wrap;color:#d6d0c4;background:rgba(255,255,255,.04);padding:8px 10px;border-radius:8px}
      .fc-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:10px}
      .fc-card{background:var(--surface-card);border:1px solid var(--border);border-radius:12px;padding:12px 14px;display:flex;flex-direction:column;gap:8px;transition:border-color .15s}
      .fc-card:hover{border-color:#d2cec3}
      .fc-card.behind{border-color:#d97706;background:#fffdf7}
      .fc-card-top{display:flex;align-items:center;justify-content:space-between;gap:6px}
      .fc-card-title{font-weight:700;font-size:13.5px;color:var(--text)}
      .fc-badge{font-size:11px;padding:2px 7px;border-radius:999px;font-weight:600;white-space:nowrap}
      .fc-badge.ok{background:#e7f6ec;color:#166534}
      .fc-badge.warm{background:#fef3c7;color:#92400e}
      .fc-badge.stale{background:#fee2e2;color:#991b1b}
      .fc-badge.na{background:var(--surface-nested);color:var(--text-secondary)}
      .fc-badge.behind{background:#fef3c7;color:#b45309;border:1px solid #fcd34d}
      .fc-nums{display:flex;align-items:baseline;justify-content:space-between;gap:8px}
      .fc-big{font-size:20px;font-weight:800;letter-spacing:-.02em}
      .fc-sub{font-size:11.5px;color:var(--text-secondary)}
      .fc-card-foot{display:flex;align-items:center;justify-content:space-between;gap:6px;padding-top:6px;border-top:1px dashed var(--border);font-size:11.5px;color:var(--text-secondary)}
      .fc-panel{background:var(--surface-card);border:1px solid var(--border);border-radius:var(--radius-card);padding:16px 20px;box-shadow:var(--shadow-card)}
      .fc-tabs{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:12px}
      .fc-tab{padding:6px 12px;border-radius:8px;border:1px solid var(--border);background:var(--surface-nested);color:var(--text-secondary);font-size:12.5px;font-weight:600;cursor:pointer}
      .fc-tab.active{background:var(--accent);color:var(--on-accent);border-color:var(--accent)}
      .fc-toolbar{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:12px}
      .fc-toolbar input{padding:7px 11px;border-radius:8px;border:1px solid var(--border-input);background:#fff;font-size:13px;min-width:220px}
      .fc-cls-pills{display:flex;gap:5px;flex-wrap:wrap}
      .fc-cls-pill{padding:4px 9px;border-radius:999px;border:1px solid var(--border);background:#fff;font-size:12px;cursor:pointer;font-weight:600;color:var(--text-secondary)}
      .fc-cls-pill.active{background:var(--accent);color:var(--on-accent);border-color:var(--accent)}
      .fc-table{width:100%;border-collapse:collapse;font-size:13px}
      .fc-table th{text-align:left;padding:8px 10px;border-bottom:1px solid var(--border);color:var(--text-secondary);font-size:12px;font-weight:600;background:var(--surface-nested)}
      .fc-table td{padding:8px 10px;border-bottom:1px solid var(--border);vertical-align:middle}
      .fc-icon{width:26px;height:26px;border-radius:5px;object-fit:cover;vertical-align:middle;margin-right:8px;background:#1e1b18;border:1px solid rgba(0,0,0,.15)}
      .fc-bis-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(360px,1fr));gap:12px}
      .fc-bis-card{border:1px solid var(--border);border-radius:12px;padding:12px 14px;background:var(--surface-nested)}
      .fc-bis-head{display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;padding-bottom:6px;border-bottom:1px solid var(--border)}
      .fc-bis-list{display:flex;flex-direction:column;gap:4px;max-height:300px;overflow:auto}
      .fc-bis-row{display:flex;align-items:center;gap:6px;font-size:12.5px;padding:3px 4px;border-radius:6px;background:#fff}
      .fc-bis-slot{width:46px;flex:0 0 auto;font-size:11px;color:var(--text-secondary)}
      .fc-census-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:16px}
      .fc-census-box{border:1px solid var(--border);border-radius:12px;padding:14px 16px;background:var(--surface-nested)}
      .fc-bar-row{display:grid;grid-template-columns:72px 1fr 104px;align-items:center;gap:8px;margin:6px 0;font-size:12.5px}
      .fc-bar-track{height:12px;border-radius:999px;background:#e7e5de;overflow:hidden}
      .fc-bar-fill{height:100%;border-radius:999px}
      .fc-macro-card{border:1px solid var(--border);border-radius:10px;padding:10px 12px;background:var(--surface-nested);margin-bottom:8px}
      .fc-macro-code{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;background:#fff;border:1px solid var(--border);border-radius:8px;padding:8px 10px;margin-top:6px;white-space:pre-wrap;word-break:break-all}
      .fc-pager{display:flex;align-items:center;justify-content:space-between;margin-top:12px;font-size:12.5px;color:var(--text-secondary)}
    `;
    document.head.appendChild(style);
  }

  function rootEl() {
    return document.getElementById('forever-console-root');
  }

  function renderShell() {
    injectStyles();
    const el = rootEl();
    if (!el) return;
    if (el.dataset.rendered === '1') return;
    el.dataset.rendered = '1';
    el.innerHTML = `
      <div class="fc-wrap">
        <div class="fc-banner" id="fc-banner">
          <div class="fc-status-row" id="fc-status-row"><span class="fc-pill meta">正在探测 Windows 数据端与本地库…</span></div>
          <div class="fc-actions">
            <button class="btn sm" id="fc-btn-pull" onclick="window.fcPullFromWindows()">📥 从 Windows 同步最新数据</button>
            <button class="btn ghost sm" id="fc-btn-daily" onclick="window.fcRunDaily()">⚡ 远程快速日更并同步</button>
            <button class="btn ghost sm" onclick="window.fcReloadAll()">刷新状态</button>
          </div>
        </div>
        <div class="fc-job" id="fc-job-box" style="display:none"></div>
        <div class="fc-panel">
          <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:10px;flex-wrap:wrap;gap:8px">
            <h3 style="font-size:15px;font-weight:700">数据板块状态与远程控制（Windows 生产端 ⇄ MacBook 本地只读库）</h3>
            <span style="font-size:12px;color:var(--text-secondary)">点击单卡「刷新并同步」将在 Windows 端重抓该板块并自动推送回本机</span>
          </div>
          <div class="fc-grid" id="fc-cards-grid"><div style="color:var(--text-secondary);font-size:13px">加载中…</div></div>
        </div>
        <div class="fc-panel">
          <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:10px;flex-wrap:wrap;gap:8px">
            <h3 style="font-size:15px;font-weight:700">Mac 本机可视化数据浏览器（离线可用）</h3>
            <span style="font-size:12px;color:var(--text-secondary)" id="fc-browse-meta"></span>
          </div>
          <div class="fc-tabs" id="fc-browse-tabs"></div>
          <div class="fc-toolbar" id="fc-browse-toolbar"></div>
          <div id="fc-browse-body"><div style="color:var(--text-secondary);font-size:13px">加载中…</div></div>
          <div class="fc-pager" id="fc-browse-pager"></div>
        </div>
      </div>
    `;
    renderBrowseTabs();
    renderBrowseToolbar();
  }

  async function loadStatus() {
    const statusRow = document.getElementById('fc-status-row');
    const grid = document.getElementById('fc-cards-grid');
    if (!statusRow || !grid) return;
    try {
      const r = await fetch('/api/forever/status', { cache: 'no-store' });
      const d = await r.json();
      state.status = d;
      const online = !!d.winOnline;
      const behindCnt = (d.rows || []).filter(x => x.behindWin).length;
      statusRow.innerHTML = `
        <span class="fc-pill ${online ? 'online' : 'offline'}">${online ? '● Windows 生产端在线' : '● Windows 生产端离线（仅浏览本机副本）'}</span>
        <span class="fc-pill meta">生产端：${h(d.winUrl || '')}</span>
        <span class="fc-pill meta">本机图标：${num(d.iconCount)} 张</span>
        ${behindCnt > 0 ? `<span class="fc-badge behind">有 ${behindCnt} 个板块落后于 Windows，建议立即同步</span>` : '<span class="fc-badge ok">本机与 Windows 同步一致</span>'}
      `;
      const pullBtn = document.getElementById('fc-btn-pull');
      const dailyBtn = document.getElementById('fc-btn-daily');
      if (pullBtn) pullBtn.disabled = !online;
      if (dailyBtn) dailyBtn.disabled = !online;

      grid.innerHTML = (d.rows || []).map(row => {
        const winTxt = row.winCount != null
          ? `Win: ${num(row.winCount)}${row.winDate ? ' (' + h(row.winDate) + ')' : ''}`
          : (online ? 'Win: 无对应计数' : 'Win: 离线');
        const refreshBtn = row.refreshTopic
          ? `<button class="btn ghost sm" style="padding:3px 8px;font-size:11.5px" ${online ? '' : 'disabled'} onclick="window.fcRefreshTopic('${h(row.refreshTopic)}','${h(row.label)}')">🔄 刷新并同步</button>`
          : `<span style="font-size:11px;color:var(--text-tertiary)">随全量构建</span>`;
        return `
          <div class="fc-card ${row.behindWin ? 'behind' : ''}">
            <div class="fc-card-top">
              <span class="fc-card-title">${h(row.label)}</span>
              ${row.behindWin ? '<span class="fc-badge behind">落后Win</span>' : levelBadge(row.level, row.age)}
            </div>
            <div class="fc-nums">
              <span class="fc-big">${num(row.count)}</span>
              <span class="fc-sub">${h(row.date || '无日期')}</span>
            </div>
            <div class="fc-sub">${h(winTxt)} · 同步 ${h(row.macSyncedAt || '—')}</div>
            <div class="fc-card-foot">
              <span>${h(row.id)}</span>
              ${refreshBtn}
            </div>
          </div>
        `;
      }).join('');
    } catch (e) {
      statusRow.innerHTML = `<span class="fc-pill offline">状态加载失败：${h(e.message)}</span>`;
    }
  }

  function renderBrowseTabs() {
    const box = document.getElementById('fc-browse-tabs');
    if (!box) return;
    box.innerHTML = BROWSE_TABS.map(t =>
      `<button type="button" class="fc-tab ${state.tab === t.id ? 'active' : ''}" onclick="window.fcSwitchTab('${t.id}')">${h(t.label)}</button>`
    ).join('');
  }

  function renderBrowseToolbar() {
    const box = document.getElementById('fc-browse-toolbar');
    if (!box) return;
    const cur = BROWSE_TABS.find(t => t.id === state.tab) || BROWSE_TABS[0];
    if (state.tab === 'census') {
      box.innerHTML = `<span style="font-size:12.5px;color:var(--text-secondary)">双源口径：大脚国服样本 + Everloot 社区样本并列展示（数据分级 L1，不做单一裁决）</span>`;
      return;
    }
    const clsHtml = cur.hasCls
      ? `<div class="fc-cls-pills">${CLASS_LIST.map(c =>
          `<button type="button" class="fc-cls-pill ${state.cls === c.id ? 'active' : ''}" onclick="window.fcSetCls('${c.id}')">${h(c.cn)}</button>`
        ).join('')}</div>`
      : '';
    box.innerHTML = `
      <input type="search" id="fc-search-input" value="${h(state.q)}" placeholder="输入关键词或物品 ID 搜索…" onkeydown="if(event.key==='Enter') window.fcDoSearch()" />
      <button type="button" class="btn sm" onclick="window.fcDoSearch()">搜索</button>
      ${state.q || state.cls ? '<button type="button" class="btn ghost sm" onclick="window.fcResetSearch()">清空筛选</button>' : ''}
      ${clsHtml}
    `;
  }

  async function loadBrowse() {
    const body = document.getElementById('fc-browse-body');
    const pager = document.getElementById('fc-browse-pager');
    const meta = document.getElementById('fc-browse-meta');
    if (!body) return;
    body.innerHTML = '<div style="padding:18px;color:var(--text-secondary);font-size:13px">正在读取 Mac 本机数据…</div>';
    if (pager) pager.innerHTML = '';
    try {
      const qs = new URLSearchParams({
        tab: state.tab,
        q: state.q,
        cls: state.cls,
        offset: String(state.offset),
        limit: String(state.limit),
      });
      const r = await fetch('/api/forever/browse?' + qs.toString(), { cache: 'no-store' });
      const d = await r.json();
      if (!d.ok) throw new Error(d.error || '查询失败');

      if (state.tab === 'census') {
        if (meta) meta.textContent = '双源人口样本';
        body.innerHTML = renderCensus(d.cn || {}, d.everloot || {});
        return;
      }

      const rows = d.rows || [];
      const total = d.total || 0;
      if (meta) meta.textContent = `共 ${num(total)} 条 · 当前显示 ${rows.length ? (state.offset + 1) + '–' + (state.offset + rows.length) : 0}`;

      if (!rows.length) {
        body.innerHTML = '<div style="padding:24px;text-align:center;color:var(--text-secondary)">没有匹配的数据</div>';
        return;
      }

      if (state.tab === 'items') body.innerHTML = renderItems(rows);
      else if (state.tab === 'bis60') body.innerHTML = renderBis60(rows);
      else if (state.tab === 'raid_t1') body.innerHTML = renderRaidT1(rows);
      else if (state.tab === 'bis30') body.innerHTML = renderBis30(rows);
      else if (state.tab === 'dungeons') body.innerHTML = renderDungeons(rows);
      else if (state.tab === 'quests') body.innerHTML = renderQuests(rows);
      else if (state.tab === 'macros') body.innerHTML = renderMacros(rows);
      else if (state.tab === 'spells') body.innerHTML = renderSpells(rows);

      if (pager && total > state.limit) {
        const prevDis = state.offset <= 0 ? 'disabled' : '';
        const nextDis = state.offset + state.limit >= total ? 'disabled' : '';
        pager.innerHTML = `
          <span>第 ${Math.floor(state.offset / state.limit) + 1} / ${Math.ceil(total / state.limit)} 页</span>
          <div style="display:flex;gap:8px">
            <button class="btn ghost sm" ${prevDis} onclick="window.fcPage(-1)">上一页</button>
            <button class="btn ghost sm" ${nextDis} onclick="window.fcPage(1)">下一页</button>
          </div>
        `;
      }
    } catch (e) {
      body.innerHTML = `<div style="padding:18px;color:var(--danger)">读取失败：${h(e.message)}</div>`;
    }
  }

  function iconTag(icon) {
    if (!icon) return '';
    return `<img class="fc-icon" src="/api/forever/icon/${encodeURIComponent(icon)}" loading="lazy" onerror="this.style.display='none'" />`;
  }

  function renderItems(rows) {
    return `
      <table class="fc-table">
        <thead><tr><th>物品</th><th>ID</th><th>部位</th><th>装等</th><th>核心属性</th><th>来源</th></tr></thead>
        <tbody>${rows.map(r => `
          <tr>
            <td>${iconTag(r.icon)}<b style="color:${qColor(r.q)}">${h(r.name)}</b></td>
            <td style="font-family:monospace;color:var(--text-secondary)">${h(r.id)}</td>
            <td>${h(r.slot || '—')}</td>
            <td>${h(r.ilvl || '—')}</td>
            <td style="font-size:12px;color:#3f3b36">${(r.stats || []).map(h).join(' · ') || '—'}</td>
            <td style="font-size:12px;color:var(--text-secondary)">${h(r.src || '—')}</td>
          </tr>
        `).join('')}</tbody>
      </table>
    `;
  }

  function renderBis60(rows) {
    return `<div class="fc-bis-grid">${rows.map(s => `
      <div class="fc-bis-card">
        <div class="fc-bis-head">
          <b style="font-size:14px">${h(s.title)}</b>
          <span class="fc-sub">${s.count} 部位 · ${h(s.fetched || '')}</span>
        </div>
        <div class="fc-bis-list">${(s.slots || []).map(g => `
          <div class="fc-bis-row">
            <span class="fc-bis-slot">${h(g.slot)}</span>
            ${iconTag(g.icon)}
            <span style="font-weight:600;color:${qColor(g.q)};flex:1">${h(g.name)}</span>
            <span style="font-size:11px;color:var(--text-secondary)">${h(g.src || '')}</span>
          </div>
        `).join('')}</div>
      </div>
    `).join('')}</div>`;
  }

  function renderRaidT1(rows) {
    return `<div class="fc-bis-grid">${rows.map(s => `
      <div class="fc-bis-card">
        <div class="fc-bis-head">
          <b style="font-size:14px">${h(s.title)}</b>
          <span class="fc-sub">${h(s.meta || '')}</span>
        </div>
        <div class="fc-bis-list">${(s.pieces || []).map(p => `
          <div class="fc-bis-row">
            <span class="fc-bis-slot">${h(p.slot || '部件')}</span>
            <span style="font-weight:600;color:#7e22ce;flex:1">${h(p.name)}</span>
            <span style="font-size:11px;color:var(--text-secondary)">iLv ${h(p.ilvl || '—')}</span>
          </div>
        `).join('')}</div>
      </div>
    `).join('')}</div>`;
  }

  function renderBis30(rows) {
    return `
      <table class="fc-table">
        <thead><tr><th>套装 ID</th><th>职业 / 专精</th><th>模式</th><th>抓取日</th><th>件数</th></tr></thead>
        <tbody>${rows.map(r => `
          <tr>
            <td style="font-family:monospace">${h(r.id)}</td>
            <td><b>${h(r.clsCn || r.cls || '')}</b> · ${h(r.spec || '')}</td>
            <td>${h(r.mode || '')}</td>
            <td>${h(r.fetched || '—')}</td>
            <td>${(r.doll || []).length} 件</td>
          </tr>
        `).join('')}</tbody>
      </table>
    `;
  }

  function renderDungeons(rows) {
    return `
      <table class="fc-table">
        <thead><tr><th>类型</th><th>副本名称</th><th>所在区域</th><th>建议等级</th><th>首领数</th><th>掉落数</th><th>任务数</th></tr></thead>
        <tbody>${rows.map(r => `
          <tr>
            <td><span class="fc-badge ${r.kind === '无限新增' ? 'ok' : (r.kind === '团队副本' ? 'warm' : 'na')}">${h(r.kind)}</span></td>
            <td><b>${h(r.nameCn)}</b></td>
            <td>${h(r.zoneCn || '—')}</td>
            <td>${h(r.levelRange || '—')}</td>
            <td>${num(r.bossCount)}</td>
            <td>${num(r.dropCount)}</td>
            <td>${num(r.questCount)}</td>
          </tr>
        `).join('')}</tbody>
      </table>
    `;
  }

  function renderQuests(rows) {
    return `
      <table class="fc-table">
        <thead><tr><th>所属副本</th><th>任务名</th><th>等级</th><th>经验</th><th>接取地点与 NPC</th><th>坐标</th></tr></thead>
        <tbody>${rows.map(r => `
          <tr>
            <td><b>${h(r.dungeon)}</b></td>
            <td>${h(r.nameCn)}</td>
            <td>${h(r.level || '—')}</td>
            <td>${num(r.xp)}</td>
            <td style="font-size:12.5px">${h(r.pickup || '—')}</td>
            <td style="font-family:monospace;font-size:12px">${h(r.coord || '—')}</td>
          </tr>
        `).join('')}</tbody>
      </table>
    `;
  }

  function renderCensus(cn, ev) {
    function normPct(v) {
      if (v === null || v === undefined || v === '') return 0;
      const n = Number(v);
      if (Number.isNaN(n)) return 0;
      return n <= 1.0 ? n * 100 : n;
    }
    function readFaction(factions, id) {
      if (Array.isArray(factions)) {
        const hit = factions.find(x => x && x.id === id);
        return hit ? normPct(hit.share ?? hit.pct ?? hit.percent) : null;
      }
      if (factions && typeof factions === 'object') {
        const raw = factions[id] ?? factions[id + 'Pct'];
        return raw != null ? normPct(raw) : null;
      }
      return null;
    }
    function renderOne(title, doc) {
      const classes = doc.classes || [];
      const prov = doc.provenance || {};
      const ally = readFaction(doc.factions, 'alliance');
      const horde = readFaction(doc.factions, 'horde');
      const winLabel = typeof doc.window === 'object' && doc.window
        ? (doc.window.label || doc.window.id || '')
        : (doc.window || '');
      const pcts = classes.map(c => normPct(c.share ?? c.pct ?? c.percent ?? 0));
      const maxPct = Math.max(1, ...pcts);
      return `
        <div class="fc-census-box">
          <div style="display:flex;justify-content:space-between;align-items:baseline;margin-bottom:8px">
            <h4 style="font-size:14.5px;font-weight:700">${h(title)}</h4>
            <span class="fc-sub">核对：${h(prov.checkedAt || doc.updatedAt || '—')}</span>
          </div>
          <div style="font-size:12.5px;color:var(--text-secondary);margin-bottom:10px">
            联盟 <b style="color:#1d4ed8">${ally != null ? ally.toFixed(1) : '—'}%</b> · 部落 <b style="color:#b91c1c">${horde != null ? horde.toFixed(1) : '—'}%</b>
            ${winLabel ? ' · 口径：' + h(winLabel) : ''}
          </div>
          ${classes.map((c, idx) => {
            const pct = pcts[idx];
            const w = Math.min(100, Math.round((pct / maxPct) * 100));
            const color = CLASS_COLOR[c.id] || '#5f7a99';
            const cntTxt = c.count ? ` <span style="color:var(--text-tertiary);font-size:11px">(${num(c.count)})</span>` : '';
            return `
              <div class="fc-bar-row">
                <span style="font-weight:600">${h(c.cn || c.id)}</span>
                <div class="fc-bar-track"><div class="fc-bar-fill" style="width:${w}%;background:${color}"></div></div>
                <span style="text-align:right;font-family:monospace">${pct.toFixed(1)}%${cntTxt}</span>
              </div>
            `;
          }).join('')}
        </div>
      `;
    }
    return `<div class="fc-census-grid">
      ${renderOne('国服大脚人口样本（CN）', cn)}
      ${renderOne('Everloot 社区样本', ev)}
    </div>`;
  }

  function renderMacros(rows) {
    return rows.map(m => {
      const body = m.body || m.macro || m.code || '';
      return `
        <div class="fc-macro-card">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px">
            <div>
              <b>${h(m.name || m.title || '宏命令')}</b>
              <span class="fc-badge na" style="margin-left:6px">${h(m.classCn || m.classId || '通用')}</span>
              ${m.category ? `<span class="fc-sub" style="margin-left:6px">${h(m.category)}</span>` : ''}
            </div>
            <button class="btn ghost sm" onclick="navigator.clipboard.writeText(${JSON.stringify(body)}).then(()=>alert('已复制宏文本'))">复制宏</button>
          </div>
          ${m.desc ? `<div class="fc-sub" style="margin-top:4px">${h(m.desc)}</div>` : ''}
          <pre class="fc-macro-code">${h(body)}</pre>
        </div>
      `;
    }).join('');
  }

  function renderSpells(rows) {
    return `
      <table class="fc-table">
        <thead><tr><th>技能名</th><th>职业</th><th>等级</th><th>说明</th></tr></thead>
        <tbody>${rows.map(r => `
          <tr>
            <td>${iconTag(r.icon)}<b>${h(r.nameCn || r.name || '')}</b></td>
            <td>${h(r.classCn || r.classId || '—')}</td>
            <td>${h(r.reqLevel || r.level || '—')}</td>
            <td style="font-size:12px;color:var(--text-secondary)">${h(String(r.desc || r.summary || '').slice(0, 120))}</td>
          </tr>
        `).join('')}</tbody>
      </table>
    `;
  }

  function startJobPoll(jobId, label) {
    state.activeJobId = jobId;
    if (state.pollTimer) clearInterval(state.pollTimer);
    const box = document.getElementById('fc-job-box');
    if (box) {
      box.style.display = 'block';
      box.innerHTML = `<div class="fc-job-head"><b>⏳ 正在执行：${h(label)}（任务 #${h(jobId)}）</b><span>运行中…</span></div><div class="fc-job-log">等待 Windows 返回日志…</div>`;
    }
    const poll = async () => {
      try {
        const r = await fetch('/api/forever/win_job/' + encodeURIComponent(jobId), { cache: 'no-store' });
        const d = await r.json();
        if (!d.ok) throw new Error(d.error || '查询失败');
        const j = d.job || {};
        const st = j.state || 'running';
        const tail = Array.isArray(j.logTail) ? j.logTail.join('\n') : String(j.logTail || '');
        const badge = st === 'done' ? '✅ 已完成' : (st === 'failed' ? '❌ 失败' : '⏳ 运行中');
        if (box) {
          box.innerHTML = `
            <div class="fc-job-head">
              <b>${badge} · ${h(label)}（#${h(jobId)}）</b>
              ${st !== 'running' ? '<button class="btn ghost sm" style="color:#efe9dc;border-color:rgba(255,255,255,.25)" onclick="document.getElementById(\'fc-job-box\').style.display=\'none\'">收起</button>' : '<span>每秒自动刷新日志</span>'}
            </div>
            <div class="fc-job-log">${h(tail || '（尚无输出）')}</div>
          `;
        }
        if (st === 'done' || st === 'failed') {
          clearInterval(state.pollTimer);
          state.pollTimer = null;
          if (st === 'done') {
            await loadStatus();
            await loadBrowse();
          }
        }
      } catch (e) {
        if (box) box.innerHTML = `<div class="fc-job-head"><b>⚠️ 任务状态轮询中断：${h(e.message)}</b></div>`;
        clearInterval(state.pollTimer);
        state.pollTimer = null;
      }
    };
    poll();
    state.pollTimer = setInterval(poll, 1600);
  }

  window.loadForeverConsole = async function () {
    renderShell();
    await loadStatus();
    if (!state.loaded) {
      state.loaded = true;
      await loadBrowse();
    }
  };

  window.fcReloadAll = async function () {
    await loadStatus();
    await loadBrowse();
  };

  window.fcPullFromWindows = async function () {
    try {
      const r = await fetch('/api/forever/pull_from_windows', { method: 'POST' });
      const d = await r.json();
      if (!d.ok) return alert('同步触发失败：' + (d.error || '未知错误'));
      startJobPoll(d.jobId, '从 Windows 同步最新数据到 MacBook');
    } catch (e) {
      alert('请求失败：' + e.message);
    }
  };

  window.fcRunDaily = async function () {
    if (!confirm('将远程通知 Windows 生产端执行快速日更，并在完成后自动同步回 MacBook，继续吗？')) return;
    try {
      const r = await fetch('/api/forever/refresh_and_pull', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'daily' }),
      });
      const d = await r.json();
      if (!d.ok) return alert('日更触发失败：' + (d.error || '未知错误'));
      startJobPoll(d.jobId, 'Windows 快速日更 + 自动同步');
    } catch (e) {
      alert('请求失败：' + e.message);
    }
  };

  window.fcRefreshTopic = async function (topic, label) {
    if (!confirm(`远程通知 Windows 重抓「${label}」并在完成后自动同步回 MacBook？`)) return;
    try {
      const r = await fetch('/api/forever/refresh_and_pull', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ topic, action: 'refresh-and-sync' }),
      });
      const d = await r.json();
      if (!d.ok) return alert('触发失败：' + (d.error || '未知错误'));
      startJobPoll(d.jobId, `刷新「${label}」并同步回 MacBook`);
    } catch (e) {
      alert('请求失败：' + e.message);
    }
  };

  window.fcSwitchTab = function (tab) {
    state.tab = tab;
    state.offset = 0;
    state.q = '';
    state.cls = '';
    renderBrowseTabs();
    renderBrowseToolbar();
    loadBrowse();
  };

  window.fcSetCls = function (cls) {
    state.cls = cls;
    state.offset = 0;
    renderBrowseToolbar();
    loadBrowse();
  };

  window.fcDoSearch = function () {
    const inp = document.getElementById('fc-search-input');
    state.q = inp ? inp.value.trim() : '';
    state.offset = 0;
    loadBrowse();
  };

  window.fcResetSearch = function () {
    state.q = '';
    state.cls = '';
    state.offset = 0;
    renderBrowseToolbar();
    loadBrowse();
  };

  window.fcPage = function (dir) {
    state.offset = Math.max(0, state.offset + dir * state.limit);
    loadBrowse();
  };
})();
