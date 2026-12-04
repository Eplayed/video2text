/* ningjing-panel.js — 宁静排版工坊（内嵌到主工作台左侧菜单）
 * 复用 /api/ningjing/* 全套后端接口，同时保留 /ningjing 独立全屏入口兼容。
 */
(function () {
  'use strict';

  function h(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function injectStyles() {
    if (document.getElementById('njp-styles')) return;
    const style = document.createElement('style');
    style.id = 'njp-styles';
    style.textContent = `
      .njp-wrap{display:flex;flex-direction:column;gap:16px}
      .njp-bar{background:var(--surface-card);border:1px solid var(--border);border-radius:var(--radius-card);padding:14px 18px;box-shadow:var(--shadow-card);display:flex;align-items:center;gap:10px;flex-wrap:wrap}
      .njp-bar select{padding:7px 10px;border-radius:8px;border:1px solid var(--border-input);background:#fff;font-size:13px;min-width:210px}
      .njp-status{font-size:12.5px;color:#166534;font-weight:600}
      .njp-grid{display:flex;flex-direction:column;gap:16px}
      .njp-card{background:var(--surface-card);border:1px solid var(--border);border-radius:var(--radius-card);padding:16px 18px;box-shadow:var(--shadow-card)}
      .njp-head{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:12px}
      .njp-title{font-size:16px;font-weight:800;color:var(--text)}
      .njp-badges{display:flex;gap:6px;flex-wrap:wrap;margin-top:6px}
      .njp-badge{font-size:11.5px;padding:2px 8px;border-radius:999px;background:var(--surface-nested);color:var(--text-secondary);border:1px solid var(--border);font-weight:600}
      .njp-badge.gold{background:#fef3c7;color:#92400e;border-color:#fcd34d}
      .njp-badge.ok{background:#e7f6ec;color:#166534;border-color:#bbf7d0}
      .njp-badge.warn{background:#fee2e2;color:#991b1b;border-color:#fecaca;cursor:pointer}
      .njp-actions{display:flex;gap:8px;flex-wrap:wrap}
      .njp-slides{display:flex;gap:12px;overflow-x:auto;padding-bottom:6px}
      .njp-slide{flex:0 0 184px;background:var(--surface-nested);border:1px solid var(--border);border-radius:10px;padding:6px;text-align:center}
      .njp-slide img{width:100%;border-radius:6px;display:block}
      .njp-slide span{display:block;font-size:11.5px;color:var(--text-secondary);margin-top:5px}
    `;
    document.head.appendChild(style);
  }

  function renderShell() {
    injectStyles();
    const root = document.getElementById('ningjing-panel-root');
    if (!root || root.dataset.rendered === '1') return;
    root.dataset.rendered = '1';
    root.innerHTML = `
      <div class="njp-wrap">
        <div class="njp-bar">
          <button class="btn sm" style="background:linear-gradient(180deg,#E5B85B,#B58728);color:#19120A;border:none;font-weight:700" onclick="window.njpGen('daily')">📰 生成日报样板图包</button>
          <select id="njp-dungeon-sel"><option value="">加载副本列表…</option></select>
          <button class="btn sm" onclick="window.njpGen('dungeon')">🏰 生成所选副本图包</button>
          <button class="btn ghost sm" onclick="window.loadNingjingPanel()">刷新列表</button>
          <a href="/ningjing" target="_blank" class="btn ghost sm" style="margin-left:auto;text-decoration:none">独立全屏打开 ↗</a>
          <span class="njp-status" id="njp-status"></span>
        </div>
        <div class="njp-grid" id="njp-pack-grid"><div style="color:var(--text-secondary);font-size:13px">正在加载已生成的宁静排版图包…</div></div>
      </div>
    `;
  }

  window.loadNingjingPanel = async function () {
    renderShell();
    const grid = document.getElementById('njp-pack-grid');
    const sel = document.getElementById('njp-dungeon-sel');
    if (!grid) return;
    try {
      const r = await fetch('/api/ningjing/list', { cache: 'no-store' });
      const d = await r.json();
      if (sel && Array.isArray(d.dungeons)) {
        const cur = sel.value;
        sel.innerHTML = d.dungeons.map(x => `<option value="${h(x.id)}">${h(x.nameCn)}（${h(x.levelRange || '')}）</option>`).join('');
        if (cur) sel.value = cur;
      }
      const packs = d.packs || [];
      if (!packs.length) {
        grid.innerHTML = '<div class="njp-card" style="text-align:center;color:var(--text-secondary)">暂无已生成的宁静排版图包。可在「今日选题」一键生成，或在上方直接生成人口普查 / 副本图包。</div>';
        return;
      }
      grid.innerHTML = packs.map(pk => {
        const slides = (pk.carousel_slides || []).map((s, idx) => `
          <div class="njp-slide">
            <a href="/media/ningjing/${encodeURIComponent(pk.pack_id)}/${h(s)}" target="_blank">
              <img src="/media/ningjing/${encodeURIComponent(pk.pack_id)}/${h(s)}" loading="lazy" />
            </a>
            <span>3:4 轮播 P${idx + 1}</span>
          </div>
        `).join('');
        const inlines = (pk.wechat_inline_cards || []).map((s, idx) => `
          <div class="njp-slide">
            <a href="/media/ningjing/${encodeURIComponent(pk.pack_id)}/${h(s)}" target="_blank">
              <img src="/media/ningjing/${encodeURIComponent(pk.pack_id)}/${h(s)}" loading="lazy" />
            </a>
            <span>公众号内嵌卡 C${idx + 1}</span>
          </div>
        `).join('');
        const rec = pk.draft_receipt
          ? `<span class="njp-badge ok">✅ 已推草稿 ${h(pk.draft_receipt.pushed_at || '')}</span>`
          : '';
        const tbs = (pk.talent_builds || []).map(tb => {
          if (tb.status === 'verified') {
            const imgL = tb.panel_img_rel
              ? ` · <a href="/media/ningjing/${encodeURIComponent(pk.pack_id)}/wechat/${h(tb.panel_img_rel)}" target="_blank" style="color:#166534">容器图</a>`
              : '';
            return `<span class="njp-badge ok">🎯 ${h(tb.class_cn)} ${h(tb.summary_text || '')}${imgL}</span>`;
          }
          return `<span class="njp-badge warn" onclick="window.njpPromptTalent('${h(pk.pack_id)}','${h(tb.class_id || '')}','${h(tb.simulator_url || '')}')" title="${h((tb.issues || []).join('；'))}">⚠️ ${h(tb.class_cn || '天赋')}需微调（点此填码重截）</span>`;
        }).join('');
        const themeLabel = pk.theme === 'grimoire' ? '复古羊皮纸手账风' : '暗调毛玻璃日报风';
        return `
          <div class="njp-card" data-pack-id="${h(pk.pack_id)}">
            <div class="njp-head">
              <div>
                <div class="njp-title">${h(pk.title || pk.pack_id)}</div>
                <div class="njp-badges">
                  <span class="njp-badge gold">${h(themeLabel)}</span>
                  ${pk.column_name ? `<span class="njp-badge">${h(pk.column_name)}</span>` : ''}
                  ${pk.generated_at ? `<span class="njp-badge">🕒 ${h(String(pk.generated_at).replace('T',' ').slice(5,16))}</span>` : ''}
                  ${pk.wechat_promo_mode === 'clean' ? '<span class="njp-badge ok">纯净破冰</span>' : (pk.wechat_promo_mode === 'native_mp' ? '<span class="njp-badge">原生小程序</span>' : '<span class="njp-badge">旧版策略</span>')}
                  ${pk.seo_keyword ? `<span class="njp-badge">🔍 ${h(pk.seo_keyword)}</span>` : ''}
                  ${rec}${tbs}
                </div>
              </div>
              <div class="njp-actions">
                <button class="btn sm" style="background:#1e7e34;border-color:#1e7e34;color:#fff" onclick="window.njpPushDraft('${h(pk.pack_id)}', this)">🚀 推送公众号草稿箱</button>
                <a class="btn sm" style="text-decoration:none" href="/media/ningjing/${encodeURIComponent(pk.pack_id)}/${h(pk.wechat_article_html || 'wechat/article.html')}" target="_blank">👁 预览公众号长文</a>
                <a class="btn ghost sm" style="text-decoration:none" href="/ningjing/carousel/${encodeURIComponent(pk.pack_id)}" target="_blank">📝 小绿书/头条配文</a>
                <a class="btn ghost sm" style="text-decoration:none" href="/api/ningjing/download_carousel_zip/${encodeURIComponent(pk.pack_id)}">📦 下载图包ZIP</a>
                <button class="btn ghost sm" onclick="window.njpRegenPack('${h(pk.pack_id)}', this)">🔄 按最新策略重生成</button>
                <button class="btn ghost sm" onclick="window.njpPromptTalent('${h(pk.pack_id)}','','')">🎯 嵌入模拟器天赋</button>
              </div>
            </div>
            <div class="njp-slides">${slides}${inlines}</div>
          </div>
        `;
      }).join('');
    } catch (e) {
      grid.innerHTML = `<div class="njp-card" style="color:var(--danger)">加载宁静工坊失败：${h(e.message)}</div>`;
    }
  };

  window.njpGen = async function (mode) {
    const st = document.getElementById('njp-status');
    const sel = document.getElementById('njp-dungeon-sel');
    if (st) st.textContent = '⏳ 正在渲染 3:4 轮播图与公众号内嵌卡（约 8~12 秒）…';
    try {
      const r = await fetch('/api/ningjing/generate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode, dungeon_id: sel ? sel.value : '' }),
      });
      const d = await r.json();
      if (!d.ok) throw new Error(d.error || '生成失败');
      const pid = d.manifest && d.manifest.pack_id ? d.manifest.pack_id : '';
      if (st) st.textContent = '✅ 生成完成（已置顶第一条，可直接点绿色按钮推公众号草稿箱）：' + (d.manifest && d.manifest.title ? d.manifest.title : '');
      await window.loadNingjingPanel();
      if (pid) {
        const card = document.querySelector(`.njp-card[data-pack-id="${CSS.escape(pid)}"]`);
        if (card) {
          card.style.boxShadow = '0 0 0 2px #1e7e34, var(--shadow-card)';
          card.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        }
      }
    } catch (e) {
      if (st) st.textContent = '❌ ' + e.message;
    }
  };

  window.njpPushDraft = async function (packId, btn, force = false) {
    const oldTxt = btn.textContent;
    btn.disabled = true;
    btn.textContent = '⏳ 上传图片并推送草稿箱…';
    try {
      const r = await fetch('/api/ningjing/push_wechat_draft', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pack_id: packId, force: Boolean(force) }),
      });
      const d = await r.json();
      if (!d.ok && d.duplicate && !force) {
        btn.disabled = false;
        btn.textContent = oldTxt;
        if (window.confirm('⚠️ 防重复推送拦截：\n' + (d.error || '该图包已推过草稿箱') + '\n\n点击「确定」原地覆盖更新原草稿（不新建重复草稿），点击「取消」放弃。')) {
          return await window.njpPushDraft(packId, btn, true);
        }
        return;
      } else if (!d.ok) {
        alert('推送失败：' + (d.error || '未知错误'));
        btn.textContent = oldTxt;
      } else {
        alert('推送成功！请登录 mp.weixin.qq.com ->「草稿箱」预览发布。\nmedia_id: ' + d.media_id);
        await window.loadNingjingPanel();
      }
    } catch (e) {
      alert('请求失败：' + e.message);
      btn.textContent = oldTxt;
    } finally {
      btn.disabled = false;
    }
  };

  window.njpPromptTalent = async function (packId, defaultCls, defaultUrl) {
    const hint = defaultUrl || '#/talent?c=hunter&p=...';
    const raw = window.prompt('粘贴「跑本无限助手」天赋模拟器分享链接（如 #/talent?c=priest&p=025...）：', hint);
    if (!raw) return;
    try {
      const r = await fetch('/api/ningjing/render_talent_panel', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pack_id: packId, class_id: defaultCls, talent_input: raw }),
      });
      const d = await r.json();
      if (!d.ok) alert(d.error || '校验未通过');
      else {
        alert('已截取 .tpanel 容器嵌入公众号长文：' + d.build.class_cn + '（' + d.build.summary_text + '）');
        await window.loadNingjingPanel();
      }
    } catch (e) {
      alert('请求失败：' + e.message);
    }
  };

  window.njpRegenPack = async function (packId, btn) {
    if (!window.confirm('确定按最新策略（纯净破冰 + 搜一搜SEO + 实测批注）重新生成该图包吗？\n（生成约需 30~45 秒，生成后置顶列表第一条）')) return;
    const oldTxt = btn.textContent;
    const st = document.getElementById('njp-status');
    btn.disabled = true;
    btn.textContent = '⏳ 提交重生成…';
    if (st) st.textContent = '⏳ 正在按最新策略重新生成 ' + packId + ' …';
    try {
      const r = await fetch('/api/ningjing/regenerate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pack_id: packId }),
      });
      const d = await r.json();
      if (!d.ok) throw new Error(d.error || '提交失败');
      if (d.sync) {
        if (st) st.textContent = '✅ 已按最新策略重生成：' + (d.manifest && d.manifest.title || packId);
        await window.loadNingjingPanel();
        return;
      }
      const jobId = d.job_id;
      const timer = setInterval(async () => {
        try {
          const jr = await (await fetch('/api/ningjing/job/' + encodeURIComponent(jobId), { cache: 'no-store' })).json();
          if (jr.progress && jr.running) {
            btn.textContent = '⏳ ' + jr.progress.slice(0, 12);
            if (st) st.textContent = '⏳ ' + jr.progress;
          }
          if (!jr.running) {
            clearInterval(timer);
            btn.disabled = false;
            btn.textContent = oldTxt;
            if (jr.error) {
              if (st) st.textContent = '❌ 重生成失败：' + jr.error;
              alert('重生成失败：' + jr.error);
            } else {
              if (st) st.textContent = '✅ 已按最新策略重生成完成：' + (jr.manifest && jr.manifest.title || '');
              await window.loadNingjingPanel();
            }
          }
        } catch (e) {
          clearInterval(timer);
          btn.disabled = false;
          btn.textContent = oldTxt;
          if (st) st.textContent = '❌ 查询状态失败：' + e.message;
        }
      }, 2000);
    } catch (e) {
      if (st) st.textContent = '❌ 重生成失败：' + e.message;
      alert('重生成失败：' + e.message);
      btn.disabled = false;
      btn.textContent = oldTxt;
    }
  };
})();