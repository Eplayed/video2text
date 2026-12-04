(() => {
  const panel = document.getElementById('today-ops');
  const picker = document.getElementById('today-channel');
  const list = document.getElementById('today-topics');
  const ngaSection = document.getElementById('today-nga-section');
  const ngaList = document.getElementById('today-nga-topics');
  const ngaMeta = document.getElementById('today-nga-meta');
  const qaSection = document.getElementById('today-qa-section');
  const qaList = document.getElementById('today-qa-topics');
  const qaMeta = document.getElementById('today-qa-meta');
  const restoreBtn = document.getElementById('today-restore-dismissed');
  const sources = document.getElementById('today-sources');
  const existing = document.getElementById('today-existing');
  const existingList = document.getElementById('today-existing-list');
  const customForm = document.getElementById('today-custom-form');
  const customTheme = document.getElementById('today-custom-theme');
  const customResults = document.getElementById('today-custom-results');
  const customStatus = document.getElementById('today-custom-status');
  let searchId = 0;

  function clearCustom() {
    searchId++;
    customResults.replaceChildren();
    customStatus.textContent = '';
  }

  function busyChannel() {
    return snapshot && snapshot.channel === picker.value
      && snapshot.existing.some(topic => topic.job && topic.job.running);
  }
  const context = document.getElementById('today-context');
  const refresh = panel.querySelector('[data-today-refresh]');
  const loadProgress = panel.querySelector('[data-today-load-progress]');
  let requestId = 0;
  let refreshTimer;
  let snapshot = null;
  // NINGJING_TODAY_HOOK
  let njMap = {by_slot: {}, by_summary: {}};
  const njActiveSlots = new Map();

  async function loadNjMap() {
    try {
      const res = await fetch('/api/ningjing/today_map', {cache: 'no-store'});
      const d = await res.json();
      if (d && d.ok) njMap = {by_slot: d.by_slot || {}, by_summary: d.by_summary || {}};
    } catch (_e) {}
  }

  function findNjInfo(topic) {
    const sid = topic.summary_id || (topic.job || {}).summary_id;
    if (sid && njMap.by_summary[String(sid)]) return njMap.by_summary[String(sid)];
    if (topic.slot_key && njMap.by_slot[topic.slot_key]) return njMap.by_slot[topic.slot_key];
    return null;
  }

  async function pushNjDraft(packId, btn, statusEl, force = false) {
    const old = btn.textContent;
    btn.disabled = true;
    btn.textContent = force ? '⏳ 原地更新原草稿…' : '⏳ 推草稿箱…';
    try {
      const resp = await fetch('/api/ningjing/push_wechat_draft', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({pack_id: packId, force: Boolean(force)})
      });
      const d = await resp.json().catch(() => ({}));
      if (resp.status === 409 && d.duplicate && !force) {
        btn.disabled = false;
        btn.textContent = old;
        if (window.confirm('⚠️ 防重复推送拦截：\n' + (d.error || '该图包已推过草稿箱') + '\n\n点击「确定」将原地覆盖更新已有草稿（不新建第二份），点击「取消」放弃。')) {
          return await pushNjDraft(packId, btn, statusEl, true);
        }
        if (statusEl) {
          statusEl.className = 'today-reason';
          statusEl.textContent = '🛡️ 已拦截重复推送，保留原草稿不变。';
        }
        return;
      }
      if (!resp.ok || !d.ok) throw new Error(d.error || ('推送失败（' + resp.status + '）'));
      if (statusEl) {
        statusEl.className = 'today-reason';
        statusEl.textContent = (d.action === 'update' ? '✅ 已原地更新原草稿' : '✅ 已推送公众号草稿箱')
          + '（media_id: ' + d.media_id + '）';
      }
      await loadNjMap();
      if (snapshot) render(snapshot);
    } catch (err) {
      if (statusEl) {
        statusEl.className = 'today-error';
        statusEl.textContent = errorMessage(err);
      } else {
        alert(errorMessage(err));
      }
      btn.disabled = false;
      btn.textContent = old;
    }
  }

  async function startNingjing(topic, channel, btn, supplements, statusEl) {
    btn.disabled = true;
    btn.textContent = '⏳ 提交宁静风…';
    if (statusEl) {
      statusEl.className = 'today-reason';
      statusEl.textContent = '正在读取素材并启动大模型结构化拆分…';
    }
    try {
      const sel = supplements ? supplements.selection() : {};
      const payload = {
        channel,
        slot_key: topic.slot_key,
        title: topic.title,
        summary_id: topic.summary_id || (topic.job || {}).summary_id || null,
        video_ids: (topic.materials || []).map(m => m.video_id).filter(Boolean),
        supplement_ids: sel.supplement_ids || [],
        source_kind: topic.source_kind || '',
        nga_threads: topic.nga_threads || [],
        seo_keyword: topic.seo_keyword || '',
      };
      const startRes = await json('/api/ningjing/from_today', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(payload)
      });
      if (!startRes.ok) throw new Error(startRes.error || '提交失败');
      const jobId = startRes.job_id;
      njActiveSlots.set(topic.slot_key, jobId);
      const timer = setInterval(async () => {
        try {
          const resp = await fetch('/api/ningjing/job/' + encodeURIComponent(jobId), {cache: 'no-store'});
          const jr = await resp.json().catch(() => ({}));
          if (!resp.ok) throw new Error(jr.error || ('查询任务失败（' + resp.status + '）'));
          if (statusEl && jr.progress && jr.running) statusEl.textContent = '⏳ ' + jr.progress;
          if (!jr.running) {
            clearInterval(timer);
            njActiveSlots.delete(topic.slot_key);
            if (jr.error) {
              if (statusEl) {
                statusEl.className = 'today-error';
                statusEl.textContent = '宁静风生成失败：' + jr.error;
              }
              btn.disabled = false;
              btn.textContent = '📘 重试宁静风';
            } else {
              await loadNjMap();
              if (snapshot) render(snapshot);
            }
          }
        } catch (e) {
          clearInterval(timer);
          njActiveSlots.delete(topic.slot_key);
          if (statusEl) {
            statusEl.className = 'today-error';
            statusEl.textContent = '宁静风生成失败：' + errorMessage(e);
          }
          btn.disabled = false;
          btn.textContent = '📘 重试宁静风';
        }
      }, 2000);
    } catch (err) {
      if (statusEl) {
        statusEl.className = 'today-error';
        statusEl.textContent = errorMessage(err);
      }
      btn.disabled = false;
      btn.textContent = '📘 一键生成宁静风';
    }
  }

  function errorMessage(error) {
    return error && error.message ? error.message : String(error);
  }

  async function json(url, options) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), API_MS);
    try {
      const response = await fetch(url, Object.assign({cache: 'no-store', signal: controller.signal}, options));
      const data = response.ok ? await response.json() : await response.json().catch(() => ({}));
      if (!response.ok || data.error) {
        const error = new Error(data.error || '请求失败（' + response.status + '）');
        error.editRequired = Boolean(data.edit_required);
        throw error;
      }
      return data;
    } catch (error) {
      if (controller.signal.aborted) throw new Error('服务响应超时，请刷新查看');
      throw error;
    } finally {
      clearTimeout(timeout);
    }
  }

  function button(label, callback, primary = false) {
    const el = document.createElement('button');
    el.type = 'button';
    el.className = 'btn sm' + (primary ? '' : ' ghost');
    el.textContent = label;
    el.addEventListener('click', callback);
    return el;
  }

  function text(tag, value, className) {
    const el = document.createElement(tag);
    el.textContent = value;
    if (className) el.className = className;
    return el;
  }

  function openTopic(topic, channel) {
    const id = Number(topic.summary_id || (topic.job || {}).summary_id);
    if (topic.has_package && id) {
      if (channel === 'wechat' && !topic.poster_package) {
        switchPage('wechat');
        openWechatDetail(id);
      } else {
        gotoPosterPage(id, channel);
      }
    } else if (id) {
      if (topic.custom && topic.materials.length === 1) openSummary(id);
      else if (topic.form === 'guide') {
        openPosterDialog(id, {channel, checklist: true});
      } else if (channel === 'wechat') {
        openWechatGenDialog(id);
        if (topic.edit_notice || (topic.job || {}).error) wxShowBlockedDraft(id);
      }
      else openPosterDialog(id);
    } else {
      switchPage('schedule');
    }
  }

  function renderSources(items) {
    const expanded = new Set(Array.from(sources.querySelectorAll('details[open]'), el => el.dataset.source));
    sources.replaceChildren();
    for (const source of items) {
      const block = document.createElement('details');
      block.className = 'today-source';
      block.dataset.source = source.label;
      block.open = expanded.has(source.label);
      const failed = source.status === 'error' || source.status === 'fail';
      block.append(text('summary', source.label + (failed ? ' · 拉取有异常' : '') +
        (source.at ? ' · ' + source.at.slice(5, 16) : ' · 暂无记录'), failed ? 'today-error' : ''));
      block.append(text('p', source.note || '暂无回执'));
      if (source.members.length) {
        const members = document.createElement('ul');
        for (const member of source.members) {
          members.append(text('li', member.author + ' · ' + (member.synced_at || '未同步') +
            ' · ' + (member.sync_note || '无回执')));
        }
        block.append(members);
      }
      sources.append(block);
    }
    const overview = sources.parentElement.querySelector('summary');
    const hasError = items.some(source => source.status === 'error' || source.status === 'fail');
    overview.textContent = hasError ? '素材源最近回执 · 有拉取异常' : '素材源最近回执';
    overview.classList.toggle('today-error', hasError);
    if (!items.length) sources.append(text('p', '暂无素材源回执'));
  }

  function supplementPicker(topic, channel) {
    const details = document.createElement('details');
    details.className = 'today-checks';
    const title = text('summary', '补充资料（可选）');
    const body = document.createElement('div');
    details.append(title, body);
    let state = null;
    let loading = false;
    details.addEventListener('toggle', async () => {
      if (!details.open || state || loading) return;
      loading = true;
      body.textContent = '正在查找与主视频相关的资料…';
      try {
        const query = new URLSearchParams({channel, slot_key: topic.slot_key,
          candidate_id: topic.candidate_id || ''});
        const data = await json('/api/ops/today/supplements?' + query);
        const selected = new Set(data.adopted);
        state = {selected, before: data.adopted};
        body.replaceChildren();
        if (!data.candidates.length) {
          body.append(text('p', '暂无强相关补充资料，可以用主视频直接生成。'));
          return;
        }
        const hint = text('p', '最多勾选 ' + data.max_items + ' 条。官方资料可用于核对口径，其他资料供编辑比对。');
        const rows = document.createElement('ul');
        for (const item of data.candidates) {
          const row = document.createElement('li');
          const label = document.createElement('label');
          label.className = 'today-supplement-option';
          const check = document.createElement('input');
          check.type = 'checkbox';
          check.checked = selected.has(item.id);
          check.addEventListener('change', () => {
            if (check.checked && selected.size >= data.max_items) {
              check.checked = false;
              hint.textContent = '已选满 ' + data.max_items + ' 条，取消一条后可再选。';
              return;
            }
            if (check.checked) selected.add(item.id);
            else selected.delete(item.id);
            title.textContent = '补充资料 · 已选 ' + selected.size + ' 条';
          });
          label.append(check, text('span', item.title + ' · ' + item.tier
            + (item.date ? ' · ' + item.date.slice(0, 10) : '')));
          row.append(label);
          if (item.why) row.append(text('div', item.why, 'today-reason'));
          rows.append(row);
        }
        if (selected.size) title.textContent = '补充资料 · 已选 ' + selected.size + ' 条';
        body.append(hint, rows);
      } catch (error) {
        body.textContent = '补充资料加载失败。' + errorMessage(error) + ' 可合上后重试。';
      } finally {
        loading = false;
      }
    });
    return {details, selection() {
      if (!state) return {};
      const ids = Array.from(state.selected);
      if (ids.length === state.before.length && state.before.every(id => state.selected.has(id))) return {};
      return {supplement_ids: ids, base_supplement_ids: state.before};
    }};
  }

  async function dismissTopic(topic, btn) {
    if (!topic || !topic.slot_key) return;
    btn.disabled = true;
    btn.textContent = '跳过中…';
    try {
      await json('/api/ops/today/dismiss', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({slot_key: topic.slot_key, title: topic.title || ''}),
      });
      await load();
    } catch (err) {
      btn.disabled = false;
      btn.textContent = '跳过';
      context.textContent = '跳过失败：' + errorMessage(err);
    }
  }

  function renderNgaTopics(topics, data) {
    if (!ngaSection || !ngaList) return;
    if (!topics || !topics.length) {
      ngaSection.hidden = true;
      ngaList.replaceChildren();
      return;
    }
    ngaSection.hidden = false;
    if (ngaMeta) ngaMeta.textContent = topics.length + ' 个热点议题';
    ngaList.replaceChildren();
    for (const topic of topics) {
      const card = document.createElement('article');
      card.className = 'today-card today-card-nga';
      card.dataset.slot = topic.slot_key;
      const head = document.createElement('header');
      if (topic.debate_tag) head.append(text('span', topic.debate_tag, 'today-tier today-tier-a'));
      const heatLabel = topic.thread_count > 1
        ? ('💬 共 ' + topic.total_replies + ' 回复 · ' + topic.thread_count + ' 帖')
        : ('💬 ' + topic.total_replies + ' 回复');
      head.append(text('span', heatLabel, 'today-nga-heat'));
      head.append(text('h3', topic.title), text('span', topic.latest_date || topic.stage || '社区热议', 'today-tag'));
      card.append(head);
      if (topic.publish_advice) {
        card.append(text('p', '📣 分发策略：' + topic.publish_advice
          + (topic.short_title ? (' ｜ 小绿书短标题（' + topic.short_title.length + '字）：' + topic.short_title) : ''), 'today-advice'));
      }
      card.append(text('p', topic.reason || '', 'today-reason'));
      if (Array.isArray(topic.nga_threads) && topic.nga_threads.length) {
        const ul = document.createElement('ul');
        ul.className = 'today-nga-threads';
        for (const th of topic.nga_threads) {
          const li = document.createElement('li');
          li.append(text('span', '💬 ' + (th.replies || 0) + ' 回', 'today-nga-rep'));
          li.append(text('span', th.subject || ''));
          if (th.date) li.append(text('span', th.date, 'today-tag'));
          if (th.url) {
            const a = document.createElement('a');
            a.href = th.url;
            a.target = '_blank';
            a.rel = 'noopener noreferrer';
            a.className = 'today-nga-ext';
            a.textContent = '原帖↗';
            li.append(a);
          }
          ul.append(li);
        }
        card.append(ul);
      }
      if (Array.isArray(topic.related_videos) && topic.related_videos.length) {
        const rv = document.createElement('p');
        rv.className = 'today-reason';
        rv.textContent = '📎 关联参考：' + topic.related_videos.map(v => v.title + '（' + v.sheet + '）').join('；');
        card.append(rv);
      }
      const actions = document.createElement('div');
      actions.className = 'today-actions';
      const njStatus = document.createElement('p');
      njStatus.className = 'today-reason';
      const njInfo = findNjInfo(topic);
      const njBtn = button(njInfo ? '🔄 重生宁静风' : '📘 一键生成宁静风', () => {
        njStatus.hidden = false;
        startNingjing(topic, data.channel, njBtn, null, njStatus);
      }, !njInfo);
      njBtn.style.borderColor = '#C9A45C';
      actions.append(njBtn);
      if (njInfo) {
        const previewBtn = button('👁 宁静排版预览', () => window.open(njInfo.article_html_url, '_blank'), true);
        const carouselBtn = button('📝 小绿书/头条图文', () => window.open(njInfo.carousel_preview_url || ('/ningjing/carousel/' + encodeURIComponent(njInfo.pack_id)), '_blank'));
        const pushBtn = button(njInfo.draft_receipt ? '✅ 再推草稿箱' : '🚀 推公众号草稿箱', () => {
          njStatus.hidden = false;
          pushNjDraft(njInfo.pack_id, pushBtn, njStatus);
        });
        actions.append(previewBtn, carouselBtn, pushBtn);
        njStatus.textContent = njInfo.draft_receipt
          ? '📘 宁静风已就绪 · 已推草稿箱（' + njInfo.draft_receipt.pushed_at + '）'
          : '📘 宁静风图包与公众号排版已就绪：' + njInfo.title;
      } else {
        njStatus.hidden = true;
      }
      const skipBtn = button('跳过', () => dismissTopic(topic, skipBtn));
      skipBtn.className = 'btn ghost sm today-skip-btn';
      actions.append(skipBtn);
      card.append(actions, njStatus);
      ngaList.append(card);
    }
  }

  function renderQaTopics(topics, data) {
    if (!qaSection || !qaList) return;
    if (!topics || !topics.length) {
      qaSection.hidden = true;
      qaList.replaceChildren();
      return;
    }
    qaSection.hidden = false;
    if (qaMeta) qaMeta.textContent = topics.length + ' 个长尾词';
    qaList.replaceChildren();
    for (const topic of topics) {
      const card = document.createElement('article');
      card.className = 'today-card today-card-qa';
      card.dataset.slot = topic.slot_key;
      const head = document.createElement('header');
      if (topic.qa_category) head.append(text('span', topic.qa_category, 'today-tier today-tier-b'));
      if (topic.seo_keyword) head.append(text('span', '主词：' + topic.seo_keyword, 'today-qa-kw'));
      head.append(text('h3', topic.title), text('span', (topic.question_count || 1) + ' 人问过 · ' + (topic.latest_date || ''), 'today-tag'));
      card.append(head);
      if (topic.publish_advice) {
        card.append(text('p', '📣 分发策略：' + topic.publish_advice
          + (topic.short_title ? (' ｜ 小绿书短标题（' + topic.short_title.length + '字）：' + topic.short_title) : ''), 'today-advice'));
      }
      card.append(text('p', topic.reason || '', 'today-reason'));
      if (Array.isArray(topic.nga_threads) && topic.nga_threads.length) {
        const ul = document.createElement('ul');
        ul.className = 'today-nga-threads';
        for (const th of topic.nga_threads) {
          const li = document.createElement('li');
          li.append(text('span', '❓ 提问', 'today-nga-rep'));
          li.append(text('span', th.subject || ''));
          if (th.date) li.append(text('span', th.date, 'today-tag'));
          if (th.url) {
            const a = document.createElement('a');
            a.href = th.url;
            a.target = '_blank';
            a.rel = 'noopener noreferrer';
            a.className = 'today-nga-ext';
            a.textContent = '原帖↗';
            li.append(a);
          }
          ul.append(li);
        }
        card.append(ul);
      }
      const actions = document.createElement('div');
      actions.className = 'today-actions';
      const njStatus = document.createElement('p');
      njStatus.className = 'today-reason';
      const njInfo = findNjInfo(topic);
      const njBtn = button(njInfo ? '🔄 重生搜一搜攻略' : '📘 一键生成搜一搜攻略', () => {
        njStatus.hidden = false;
        startNingjing(topic, data.channel, njBtn, null, njStatus);
      }, !njInfo);
      njBtn.style.borderColor = '#3c9d8b';
      actions.append(njBtn);
      if (njInfo) {
        const previewBtn = button('👁 宁静排版预览', () => window.open(njInfo.article_html_url, '_blank'), true);
        const carouselBtn = button('📝 小绿书/头条图文', () => window.open(njInfo.carousel_preview_url || ('/ningjing/carousel/' + encodeURIComponent(njInfo.pack_id)), '_blank'));
        const pushBtn = button(njInfo.draft_receipt ? '✅ 再推草稿箱' : '🚀 推公众号草稿箱', () => {
          njStatus.hidden = false;
          pushNjDraft(njInfo.pack_id, pushBtn, njStatus);
        });
        actions.append(previewBtn, carouselBtn, pushBtn);
        njStatus.textContent = njInfo.draft_receipt
          ? '📘 搜一搜攻略已就绪 · 已推草稿箱（' + njInfo.draft_receipt.pushed_at + '）'
          : '📘 搜一搜攻略与公众号排版已就绪：' + njInfo.title;
      } else {
        njStatus.hidden = true;
      }
      const skipBtn = button('跳过', () => dismissTopic(topic, skipBtn));
      skipBtn.className = 'btn ghost sm today-skip-btn';
      actions.append(skipBtn);
      card.append(actions, njStatus);
      qaList.append(card);
    }
  }

  function render(data) {
    if (restoreBtn) {
      const cnt = Number(data.dismissed_count || 0);
      restoreBtn.hidden = cnt <= 0;
      restoreBtn.textContent = '恢复已跳过 (' + cnt + ')';
    }
    if (!data.topics.length) {
      list.replaceChildren(text('p', '近期没有未做过的视频新题，可直接挑下方 NGA 社区热议，或在自定义选题搜索素材。'));
    } else {
      renderTopics(list, data.topics, data);
      if (data.mix_summary) {
        const ms = data.mix_summary;
        const bar = document.createElement('div');
        bar.className = 'today-mix-bar';
        bar.textContent = '📊 排产分工（目标 ' + ms.target_a_pct + '% A类 / ' + ms.target_b_pct
          + '% B类）：今日推荐 A类 ' + ms.actual_a + ' 篇（' + ms.actual_a_pct + '%）· B类 '
          + ms.actual_b + ' 篇（' + ms.actual_b_pct + '%）｜候选池 A=' + ms.pool_a + ' / B=' + ms.pool_b
          + '｜公众号每日最多开 ' + (ms.daily_notify_cap || 1) + ' 次群发通知（仅给 A类），B类关闭通知吃搜一搜';
        list.prepend(bar);
      }
    }
    renderNgaTopics(data.nga_topics || [], data);
    renderQaTopics(data.nga_qa_topics || [], data);
    existing.hidden = !data.existing.length;
    existing.querySelector('summary').textContent = '待审与在制稿件 · ' + data.existing.length + ' 篇';
    if (busyChannel()) existing.open = true;
    renderTopics(existingList, data.existing, data);
    const generate = customResults.querySelector('[data-custom-generate]');
    if (generate) generate.disabled = Boolean(busyChannel() || !data.generation_enabled);
  }

  function renderTopics(container, topics, data) {
    container.replaceChildren();
    for (const topic of topics) {
      const job = topic.job || {};
      const notice = job.running ? null : topic.edit_notice;
      const failure = job.error || topic.task_error;
      const card = document.createElement('article');
      card.className = 'today-card';
      card.dataset.slot = topic.slot_key;
      const head = document.createElement('header');
      const stage = job.running ? '生成中' : notice ? '草稿待修改' : topic.stage;
      if (topic.tier) {
        const tierBadge = text('span', topic.tier_label || (topic.tier + '类'),
          'today-tier ' + (topic.tier === 'A' ? 'today-tier-a' : 'today-tier-b'));
        head.append(tierBadge);
      }
      head.append(text('h3', topic.title), text('span', stage, notice ? 'today-tag today-error' : 'today-tag'));
      card.append(head);
      if (topic.publish_advice) {
        card.append(text('p', '📣 分发策略：' + topic.publish_advice
          + (topic.short_title ? (' ｜ 小绿书短标题（' + topic.short_title.length + '字）：' + topic.short_title) : ''), 'today-advice'));
      }
      card.append(text('p', topic.reason, 'today-reason'));
      if (topic.angle) card.append(text('p', topic.angle));
      if (topic.materials.length) {
        const materials = document.createElement('ul');
        materials.className = 'today-materials';
        for (const material of topic.materials) {
          const item = document.createElement('li');
          const heading = material.title === topic.title ? '主视频' : (material.title || '素材 ' + material.video_id);
          const name = [heading, material.author, material.date]
            .filter(Boolean).join(' · ');
          if (material.sheet && material.row) {
            const link = button(name, () => gotoMaterial(material.sheet, Number(material.row)));
            link.className = 'today-link';
            item.append(link);
          } else {
            item.textContent = name;
          }
          materials.append(item);
        }
        card.append(materials);
      }
      const supplements = !topic.custom && !topic.summary_id && !job.summary_id && !job.running && topic.materials.length
        ? supplementPicker(topic, data.channel) : null;
      if (supplements) card.append(supplements.details);
      const actions = document.createElement('div');
      actions.className = 'today-actions';
      if (topic.has_package) {
        actions.append(button('查看待审稿', () => openTopic(topic, data.channel), true));
        if (topic.form === 'guide' && topic.summary_id) {
          actions.append(button('编辑攻略清单',
            () => openPosterDialog(topic.summary_id, {channel: data.channel, checklist: true})));
        }
      } else if (!job.running && topic.form === 'guide' && (topic.summary_id || job.summary_id)) {
        const sid = Number(topic.summary_id || job.summary_id);
        actions.append(button('⚡ 一键出图直达成品', () => {
          if (typeof pkOneClickToDetail === 'function') pkOneClickToDetail(sid, data.channel);
          else openTopic(topic, data.channel);
        }, true));
        actions.append(button('手动微调清单', () => openPosterDialog(sid, {channel: data.channel, checklist: true})));
        actions.append(button('看整合稿', () => openSummary(sid)));
      } else if (notice) {
        actions.append(button('修改草稿', () => openTopic(topic, data.channel), true));
      } else {
        const hasSummary = Boolean(topic.summary_id || job.summary_id);
        const generate = button(job.running ? '生成中…' : hasSummary ? '⚡ 继续生成图文成品'
          : failure ? '⚡ 重试一键生成' : '⚡ 一键生成图文成品',
          () => start(topic, data.channel, generate, supplements ? supplements.selection() : {}), true);
        generate.disabled = Boolean(busyChannel()) || !data.generation_enabled;
        actions.append(generate);
        if (topic.summary_id || job.summary_id) {
          actions.append(button('查看并编辑草稿', () => openTopic(topic, data.channel)));
        }
      }
      const njStatus = document.createElement('p');
      njStatus.className = 'today-reason';
      const njInfo = findNjInfo(topic);
      if (topic.materials.length || topic.summary_id || job.summary_id) {
        const njBtn = button(njInfo ? '🔄 重生宁静风' : '📘 一键生成宁静风', () => {
          njStatus.hidden = false;
          startNingjing(topic, data.channel, njBtn, supplements, njStatus);
        }, !njInfo && !topic.has_package);
        njBtn.style.borderColor = '#C9A45C';
        actions.append(njBtn);
      }
      if (njInfo) {
        const previewBtn = button('👁 宁静排版预览', () => window.open(njInfo.article_html_url, '_blank'), true);
        const carouselBtn = button('📝 小绿书/头条图文', () => window.open(njInfo.carousel_preview_url || ('/ningjing/carousel/' + encodeURIComponent(njInfo.pack_id)), '_blank'));
        const pushBtn = button(njInfo.draft_receipt ? '✅ 再推草稿箱' : '🚀 推公众号草稿箱', () => {
          njStatus.hidden = false;
          pushNjDraft(njInfo.pack_id, pushBtn, njStatus);
        });
        actions.append(previewBtn, carouselBtn, pushBtn);
        njStatus.textContent = njInfo.draft_receipt
          ? '📘 宁静风已就绪 · 已推草稿箱（' + njInfo.draft_receipt.pushed_at + '）'
          : '📘 宁静风图包与公众号排版已就绪：' + njInfo.title;
      } else {
        njStatus.hidden = true;
      }
      if (!topic.summary_id && !job.running && !topic.has_package && !topic.custom) {
        const skipBtn = button('跳过', () => dismissTopic(topic, skipBtn));
        skipBtn.className = 'btn ghost sm today-skip-btn';
        actions.append(skipBtn);
      }
      card.append(actions, njStatus);
      if (notice) {
        card.append(text('p', notice.message, 'today-reason'));
        if (notice.issues.length) {
          const details = document.createElement('details');
          details.className = 'today-checks';
          details.append(text('summary', '查看 ' + notice.issues.length + ' 条检查结果'));
          const checks = document.createElement('ul');
          for (const issue of notice.issues) checks.append(text('li', issue));
          details.append(checks);
          card.append(details);
        }
      } else if (job.running || failure) {
        const progress = text('p', job.running ? job.progress : failure,
          job.running ? 'today-reason' : 'today-error');
        if (job.running) {
          progress.dataset.todayProgress = '';
          progress.setAttribute('role', 'status');
          const bar = document.createElement('progress');
          bar.className = 'today-job-progress';
          bar.setAttribute('aria-label', '图文生成进度');
          card.append(bar);
        }
        card.append(progress);
      }
      container.append(card);
    }
  }

  async function poll(id, channel, slot) {
    if (id !== requestId || currentView !== 'dashboard') return;
    const progress = existingList.querySelector('[data-slot="' + slot + '"] [data-today-progress]');
    try {
      const data = await json('/api/ops/today/status?channel=' + encodeURIComponent(channel)
        + '&slot_key=' + encodeURIComponent(slot));
      if (id !== requestId || currentView !== 'dashboard') return;
      if (!data.job || !data.job.running) {
        await load();
        if (data.job && !data.job.error && data.job.summary_id && typeof gotoPosterPage === 'function') {
          const hit = (snapshot && snapshot.existing || []).find(t => t.slot_key === slot);
          if (hit && hit.has_package) gotoPosterPage(Number(data.job.summary_id), channel);
        }
        return;
      }
      if (progress && progress.textContent !== data.job.progress) progress.textContent = data.job.progress;
      refreshTimer = setTimeout(() => poll(id, channel, slot), 3000);
    } catch (error) {
      if (id !== requestId || currentView !== 'dashboard') return;
      if (progress) progress.textContent = '暂时读不到生成进度，正在重连。';
      refreshTimer = setTimeout(() => poll(id, channel, slot), 5000);
    }
  }

  async function load(manual = false) {
    const id = ++requestId;
    clearTimeout(refreshTimer);
    if (currentView !== 'dashboard') return;
    refresh.disabled = true;
    refresh.textContent = '刷新中…';
    context.textContent = '正在读取今日选题…';
    loadProgress.hidden = false;
    try {
      const [data] = await Promise.all([json('/api/ops/today?channel=' + encodeURIComponent(picker.value)), loadNjMap()]);
      if (id !== requestId || currentView !== 'dashboard') return;
      const sameTopics = snapshot && snapshot.channel === data.channel
        && JSON.stringify([snapshot.topics, snapshot.nga_topics, snapshot.nga_qa_topics, snapshot.dismissed_count, snapshot.existing]) === JSON.stringify([data.topics, data.nga_topics, data.nga_qa_topics, data.dismissed_count, data.existing]);
      const generationChanged = snapshot && snapshot.generation_enabled !== data.generation_enabled;
      snapshot = data;
      const refreshed = manual ? (sameTopics ? '已刷新 · 当前选题无变化 · ' : '已刷新 · ') : '';
      context.textContent = refreshed + data.today + (data.last_match ? ' · 最近成功匹配 ' + String(data.last_match.finished_at || '').slice(5, 16) : ' · 暂无成功匹配')
        + (data.match_error ? ' · 最新匹配失败：' + data.match_error : '')
        + (data.text_model ? ' · ' + data.text_model : ' · 待配置 DeepSeek V4 Pro')
        + (data.text_model && !data.generation_enabled ? ' · 图文生成已暂停' : '');
      if (!manual || !sameTopics || generationChanged) render(data);
      renderSources(data.sources);
      const active = data.existing.find(topic => topic.job && topic.job.running);
      if (active) refreshTimer = setTimeout(() => poll(id, data.channel, active.slot_key), 3000);
    } catch (error) {
      if (id !== requestId || currentView !== 'dashboard') return;
      context.textContent = '今日选题刷新失败。' + errorMessage(error);
      if (snapshot && snapshot.channel === picker.value) {
        if (snapshot.existing.some(topic => topic.job && topic.job.running)) {
          refreshTimer = setTimeout(load, 5000);
        }
      } else {
        list.replaceChildren(button('重试', () => load(true)));
      }
    } finally {
      if (id === requestId) {
        refresh.disabled = false;
        refresh.textContent = '刷新';
        loadProgress.hidden = true;
      }
    }
  }

  async function start(topic, channel, target, supplements) {
    target.disabled = true;
    const original = target.textContent;
    target.textContent = '提交中…';
    try {
      await json('/api/ops/today/generate', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(Object.assign({channel, slot_key: topic.slot_key, candidate_id: topic.candidate_id, auto_render: true}, supplements)),
      });
      await load();
    } catch (error) {
      if (channel !== picker.value || currentView !== 'dashboard') return;
      if (error.editRequired) {
        await load();
        return;
      }
      target.disabled = false;
      target.textContent = original;
      context.textContent = errorMessage(error);
    }
  }

  customTheme.addEventListener('input', clearCustom);
  customForm.addEventListener('submit', async event => {
    event.preventDefault();
    clearCustom();
    const id = searchId;
    const channel = picker.value;
    const theme = customTheme.value.trim();
    customStatus.textContent = '正在搜索素材库…';
    try {
      const data = await json('/api/ops/today/custom?' + new URLSearchParams({channel, theme}));
      if (id !== searchId) return;
      if (!data.materials.length) {
        customStatus.textContent = '没有找到有转写的相关视频，可以换一两个具体关键词。';
        return;
      }
      const rows = document.createElement('ul');
      for (const material of data.materials) {
        const row = document.createElement('li');
        const label = document.createElement('label');
        label.className = 'today-supplement-option';
        const check = document.createElement('input');
        check.type = 'checkbox';
        check.value = material.video_id;
        label.append(check, text('span', [material.title, material.author, material.date,
          material.version_note].filter(Boolean).join(' · ')));
        row.append(label);
        if (material.sheet && material.row) {
          const view = button('查看素材', () => gotoMaterial(material.sheet, Number(material.row)));
          view.className = 'today-link';
          row.append(view);
        }
        rows.append(row);
      }
      const generate = button('生成整合稿', async () => {
        const video_ids = Array.from(rows.querySelectorAll('input:checked'), item => Number(item.value));
        if (!video_ids.length || video_ids.length > 4) {
          customStatus.textContent = '请勾选 1 至 4 条素材。';
          return;
        }
        generate.disabled = true;
        customStatus.textContent = '正在提交整合稿…';
        try {
          await json('/api/ops/today/custom', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({channel, theme, video_ids, auto_render: true}),
          });
          if (id !== searchId) return;
          customStatus.textContent = '已提交，进度和稿件见下方「待审与在制稿件」。';
          existing.open = true;
          await load();
        } catch (error) {
          if (id !== searchId) return;
          customStatus.textContent = errorMessage(error);
          generate.disabled = Boolean(busyChannel());
        }
      }, true);
      rows.addEventListener('change', () => {
        generate.textContent = rows.querySelectorAll('input:checked').length > 1
          ? '生成攻略清单' : '生成整合稿';
      });
      generate.dataset.customGenerate = '';
      generate.disabled = Boolean(busyChannel() || (snapshot && !snapshot.generation_enabled));
      customResults.append(rows, generate);
      customStatus.textContent = '勾选 1 至 4 条素材。选多条会合成一个主题的攻略清单。';
    } catch (error) {
      if (id === searchId) customStatus.textContent = errorMessage(error);
    }
  });

  picker.addEventListener('change', () => {
    clearCustom();
    existing.open = false;
    existing.hidden = true;
    existingList.replaceChildren();
    list.replaceChildren(text('p', '正在加载选题…'));
    load();
  });
  refresh.addEventListener('click', () => load(true));
  if (restoreBtn) {
    restoreBtn.addEventListener('click', async () => {
      restoreBtn.disabled = true;
      try {
        await json('/api/ops/today/restore_dismissed', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({}),
        });
        await load();
      } catch (err) {
        context.textContent = '恢复失败：' + errorMessage(err);
      } finally {
        restoreBtn.disabled = false;
      }
    });
  }
  window.loadTodayOps = load;
})();
