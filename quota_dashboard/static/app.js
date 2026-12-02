'use strict';

const providers = {
  codex: { name: 'Codex', mark: 'C' },
  deepseek: { name: 'DeepSeek', mark: 'D', keyLabel: 'DeepSeek API Key' },
  mimo: { name: 'MiMo', mark: 'M', keyLabel: 'MiMo SK' },
};
const workspace = document.querySelector('#workspace');
const confirmDialog = document.querySelector('#confirm');
const announcement = document.querySelector('#announcement');
const validViews = ['overview', 'settings', 'edit', 'auth'];
let accounts = [];
let accountsLoaded = false;
let accountsError = '';
let settingsFilters = { platform: '', q: '' };
let cancellingFocus;
let refreshInFlight = false;
let stopGooglePolling;

function escapeHtml(value = '') {
  const entities = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  return String(value).replace(/[&<>"']/g, (character) => entities[character]);
}
const h = escapeHtml;

function readRoute() {
  const query = new URLSearchParams(location.search);
  const view = query.get('view');
  const platform = query.get('platform');
  return {
    view: validViews.includes(view) ? view : 'overview',
    platform: Object.hasOwn(providers, platform) ? platform : '',
    q: query.get('q') || '',
    id: query.get('id') || '',
    provider: Object.hasOwn(providers, query.get('provider')) ? query.get('provider') : 'codex',
  };
}
let route = readRoute();
if (route.view === 'settings') settingsFilters = { platform: route.platform, q: route.q };

function href(values) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value) query.set(key, value);
  }
  return `?${query}`;
}

function navigate(next) {
  history.pushState(null, '', href(next));
  route = readRoute();
  if (route.view === 'settings') settingsFilters = { platform: route.platform, q: route.q };
  render();
  window.scrollTo(0, 0);
  workspace.querySelector('h1')?.focus({ preventScroll: true });
}

function announce(message) {
  announcement.textContent = '';
  requestAnimationFrame(() => { announcement.textContent = message; });
}

async function apiFetch(path, options = {}) {
  const response = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  });
  let payload = {};
  try { payload = await response.json(); } catch { /* 非 JSON 响应按空负载处理 */ }
  if (!response.ok) throw new Error(payload.error || `请求失败（HTTP ${response.status}）`);
  return payload;
}

async function copyText(text) {
  if (!navigator.clipboard) return false;
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

let accountsSnapshot = '';
let settingsState = { intervalMinutes: 15, allowed: [5, 10, 15, 30, 60] };
let settingsLoadError = '';

async function loadSettings() {
  try {
    const payload = await apiFetch('/api/settings');
    const minutes = Number(payload.refresh_interval_minutes);
    if (minutes > 0) settingsState.intervalMinutes = minutes;
    if (Array.isArray(payload.allowed_intervals) && payload.allowed_intervals.length) {
      settingsState.allowed = payload.allowed_intervals.map(Number).filter(value => value > 0);
    }
    settingsLoadError = '';
  } catch (error) {
    settingsLoadError = error.message;
  }
  if (route.view === 'settings') syncRefreshIntervalControl();
}

function refreshIntervalOptions() {
  const options = settingsState.allowed.map((minutes) =>
    `<option value="${minutes}" ${minutes === settingsState.intervalMinutes ? 'selected' : ''}>每 ${minutes} 分钟</option>`
  );
  if (!settingsState.allowed.includes(settingsState.intervalMinutes)) {
    // 服务端存在不在白名单内的历史值（如手工编辑状态文件）：保留为可见选项。
    options.push(
      `<option value="${settingsState.intervalMinutes}" selected>每 ${settingsState.intervalMinutes} 分钟</option>`
    );
  }
  return options.join('');
}

function syncRefreshIntervalControl() {
  const row = workspace.querySelector('[aria-label="后台刷新"]');
  if (!row) return;
  const select = row.querySelector('select');
  if (select) {
    select.innerHTML = refreshIntervalOptions();
    select.value = String(settingsState.intervalMinutes);
  }
  const note = row.querySelector('#settings-note');
  if (note) {
    note.textContent = settingsLoadError
      ? `设置加载失败：${settingsLoadError}，当前显示可能不是服务端的间隔。`
      : '';
  }
}

async function applyRefreshInterval(minutes) {
  if (!Number.isInteger(minutes) || !settingsState.allowed.includes(minutes)) {
    syncRefreshIntervalControl();
    return;
  }
  try {
    const payload = await apiFetch('/api/settings/refresh-interval', {
      method: 'POST',
      body: JSON.stringify({ minutes }),
    });
    settingsState.intervalMinutes = Number(payload.refresh_interval_minutes) || minutes;
    settingsLoadError = '';
    announce(`刷新间隔已设为每 ${minutes} 分钟`);
  } catch (error) {
    announce(`刷新间隔修改失败：${error.message}`);
  } finally {
    syncRefreshIntervalControl();
  }
}

async function loadAccounts() {
  const firstLoad = !accountsLoaded;
  try {
    const payload = await apiFetch('/api/accounts');
    accounts = Array.isArray(payload.accounts) ? payload.accounts : [];
    accountsError = '';
  } catch (error) {
    accounts = [];
    accountsError = error.message;
  }
  accountsLoaded = true;
  // 数据未变化时跳过重渲染：刷新轮询不打断展开的明细与焦点。
  const snapshot = JSON.stringify([accounts, accountsError]);
  const changed = snapshot !== accountsSnapshot;
  accountsSnapshot = snapshot;
  if (route.view === 'overview' || route.view === 'settings') {
    if (changed) renderResults();
  } else if (firstLoad && route.id) {
    // 深链接的账号数据首次到达时渲染；后续刷新由调用方决定，避免渲染循环。
    render();
  }
}

function backLink() {
  return `<a class="back" href="${h(href({ view: 'settings', ...settingsFilters }))}" data-back>←　返回配置管理</a>`;
}

function heading(title, description, actions = '') {
  return `<div class="page-head"><div><h1 tabindex="-1">${h(title)}</h1><p>${h(description)}</p></div>${actions}</div>`;
}

function platformOptions(current, includeAll = false) {
  return `${includeAll ? '<option value="">全部平台</option>' : ''}${Object.entries(providers).map(([id, value]) =>
    `<option value="${id}" ${current === id ? 'selected' : ''}>${value.name}</option>`
  ).join('')}`;
}

function toolbar() {
  return `<div class="toolbar">
    <div class="filters">
      <label class="search"><span class="sr-only">搜索账号名称</span><input class="field" id="search" type="search" autocomplete="off" placeholder="搜索账号名称" value="${h(route.q)}"></label>
      <label><span class="sr-only">按平台筛选</span><select class="field" id="platform-filter">${platformOptions(route.platform, true)}</select></label>
    </div>
    <span class="result-count" id="count"></span>
  </div>`;
}

function visibleAccounts() {
  const term = route.q.trim().toLocaleLowerCase();
  return accounts.filter((account) =>
    (!route.platform || account.provider === route.platform) &&
    account.name.toLocaleLowerCase().includes(term)
  );
}

function status(account) {
  if (account.failed) return '<span class="status issue">刷新失败</span>';
  if (account.connection !== 'connected') return '<span class="status issue">待连接</span>';
  return '<span class="status">已连接</span>';
}

function glyph(account) {
  return `<span class="glyph" aria-hidden="true">${providers[account.provider]?.mark || '?'}</span>`;
}

function providerName(account) {
  return providers[account.provider]?.name || account.provider;
}

const CLOCK_FORMAT = new Intl.DateTimeFormat('zh-CN', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
const DAY_FORMAT = new Intl.DateTimeFormat('zh-CN', { year: 'numeric', month: '2-digit', day: '2-digit' });
const FULL_CLOCK_FORMAT = new Intl.DateTimeFormat('zh-CN', {
  hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
});

function displayClock(value, full = false) {
  const time = new Date(value);
  if (Number.isNaN(time.getTime())) return '';
  const clock = (full ? FULL_CLOCK_FORMAT : CLOCK_FORMAT).format(time);
  const day = DAY_FORMAT.format(time);
  return !full && day === DAY_FORMAT.format(new Date()) ? clock : `${day} ${clock}`;
}

const QUOTA_PERCENT_FORMAT = new Intl.NumberFormat('zh-CN', { style: 'percent', maximumSignificantDigits: 6 });
const GOOGLE_POLL_INTERVAL_MS = 3000;
const GOOGLE_POLL_RETRY_MS = 10000;
const GOOGLE_POLL_TIMEOUT_MS = 5000;
const GOOGLE_SNAPSHOT_LABELS = {
  ready: '已收到快照（最近一次）',
  missing: '未收到快照',
  invalid: '快照无法读取',
};

function googleSnapshotTime(value) {
  return typeof value === 'string' ? displayClock(value, true) || value : '';
}

function googleResetDelay(seconds) {
  const parts = [];
  for (const [unit, size] of [['天', 86400], ['小时', 3600], ['分钟', 60], ['秒', 1]]) {
    const amount = Math.floor(seconds / size);
    if (amount) parts.push(`${amount} ${unit}`);
    seconds %= size;
  }
  return parts.join(' ') || '0 秒';
}

function googleBucketRow([id, bucket]) {
  const values = [];
  if (bucket.disabled) values.push('已停用');
  if (bucket.remaining_fraction !== undefined) {
    values.push(`剩余 ${QUOTA_PERCENT_FORMAT.format(bucket.remaining_fraction)}`);
  }
  if (bucket.remaining_amount !== undefined) values.push(`剩余数量 ${bucket.remaining_amount}`);
  if (values.length === 0) values.push('未提供余量');
  if (bucket.reset_time) {
    values.push(`${googleSnapshotTime(bucket.reset_time)} 重置`);
  } else if (Number.isFinite(bucket.reset_in_seconds) && bucket.reset_in_seconds >= 0) {
    values.push(`接收时距重置 ${googleResetDelay(bucket.reset_in_seconds)}`);
  }
  return `<li><strong>${h(id)}</strong><span>${h(values.join(' · '))}</span></li>`;
}

function googleSettings() {
  return `<section class="panel google-settings" id="google-settings" aria-labelledby="google-settings-title">
    <div class="code-head">
      <h2 id="google-settings-title">Google AI（Antigravity）</h2>
      <span class="status google-snapshot-status" id="google-snapshot-status" role="status">正在检查快照…</span>
    </div>
    <div id="google-snapshot-details" hidden>
      <p class="muted">快照接收时间 <time id="google-snapshot-time"></time></p>
      <ul id="google-snapshot-buckets" class="google-buckets" aria-label="已收到的额度桶"></ul>
    </div>
    <div id="google-statusline-setup" hidden>
      <div class="code-head">
        <p class="muted">将此片段合并到 Antigravity CLI 的设置 JSON。</p>
        <div class="actions">
          <output class="muted" id="google-copy-feedback"></output>
          <button class="button" type="button" id="google-statusline-copy">复制配置</button>
        </div>
      </div>
      <pre id="google-statusline-json"></pre>
    </div>
    <div id="google-official-links" class="actions" hidden>
      <a class="button" id="google-one-credits" target="_blank" rel="noopener noreferrer">Google One AI 积分</a>
      <a class="button" id="gemini-apps-usage" target="_blank" rel="noopener noreferrer">Gemini Apps 用量</a>
      <span class="muted">在 Gemini Apps 中查看「设置 → 使用限额」</span>
    </div>
  </section>`;
}

function showGoogleStatus(status, label, ready) {
  if (status.textContent !== label) status.textContent = label;
  status.classList.toggle('issue', !ready);
}

function showGoogleSnapshot(view, snapshot) {
  const ready = snapshot.state === 'ready';
  showGoogleStatus(view.status, GOOGLE_SNAPSHOT_LABELS[snapshot.state], ready);
  view.details.hidden = !ready;
  if (ready) {
    const { time, buckets } = view;
    const clock = googleSnapshotTime(snapshot.observed_at);
    if (time.dateTime !== snapshot.observed_at) time.dateTime = snapshot.observed_at;
    if (time.textContent !== clock) time.textContent = clock;
    const rows = Object.entries(snapshot.quota)
      .filter(([, bucket]) => bucket && typeof bucket === 'object' && !Array.isArray(bucket))
      .map(googleBucketRow).join('');
    if (view.renderedRows !== rows) {
      buckets.innerHTML = rows;
      view.renderedRows = rows;
    }
  }

  const config = snapshot.statusline_config ? JSON.stringify(snapshot.statusline_config, null, 2) : '';
  if (view.frame.textContent !== config) {
    view.frame.textContent = config;
    view.copyFeedback.value = '';
  }
  view.setup.hidden = !config;

  const official = snapshot.official_links;
  const credits = official?.google_one_credits;
  const gemini = official?.gemini_apps_usage;
  view.links.hidden = !credits || !gemini;
  if (credits && view.credits.getAttribute('href') !== credits) view.credits.href = credits;
  if (gemini && view.gemini.getAttribute('href') !== gemini) view.gemini.href = gemini;
}

function startGooglePolling(section) {
  const view = {
    status: section.querySelector('#google-snapshot-status'),
    details: section.querySelector('#google-snapshot-details'),
    time: section.querySelector('#google-snapshot-time'),
    buckets: section.querySelector('#google-snapshot-buckets'),
    setup: section.querySelector('#google-statusline-setup'),
    frame: section.querySelector('#google-statusline-json'),
    copyFeedback: section.querySelector('#google-copy-feedback'),
    links: section.querySelector('#google-official-links'),
    credits: section.querySelector('#google-one-credits'),
    gemini: section.querySelector('#gemini-apps-usage'),
    renderedRows: '',
  };
  section.querySelector('#google-statusline-copy').addEventListener('click', () => copyGoogleStatusline(view));
  let timer;
  let request;

  function stop() {
    clearTimeout(timer);
    request?.abort();
    request = null;
  }

  async function poll() {
    const controller = new AbortController();
    request = controller;
    const timeout = setTimeout(() => controller.abort(), GOOGLE_POLL_TIMEOUT_MS);
    let error = '暂时无法检查快照';
    try {
      const snapshot = await apiFetch('/api/google/snapshot', { signal: controller.signal });
      if (request !== controller) return;
      const state = snapshot?.state;
      const validState = typeof state === 'string' && Object.hasOwn(GOOGLE_SNAPSHOT_LABELS, state);
      const quota = snapshot?.quota;
      const validQuota = state !== 'ready' || (quota && typeof quota === 'object' && !Array.isArray(quota));
      if (!validState || !validQuota) {
        error = '快照响应格式有误';
        return;
      }
      error = '暂时无法显示快照';
      showGoogleSnapshot(view, snapshot);
      error = '';
    } catch {
      // 读取或展示失败时保留当前快照，并继续尝试。
    } finally {
      clearTimeout(timeout);
      if (request === controller) {
        request = null;
        if (section.isConnected) {
          if (!document.hidden) timer = setTimeout(poll, error ? GOOGLE_POLL_RETRY_MS : GOOGLE_POLL_INTERVAL_MS);
          if (error) {
            const label = view.details.hidden ? error : `${error}，显示上次接收的数据`;
            showGoogleStatus(view.status, label, false);
          }
        }
      }
    }
  }

  function syncVisibility() {
    stop();
    if (!document.hidden) poll();
  }

  document.addEventListener('visibilitychange', syncVisibility);
  poll();
  return () => {
    document.removeEventListener('visibilitychange', syncVisibility);
    stop();
  };
}

async function copyGoogleStatusline({ frame, copyFeedback }) {
  const config = frame.textContent;
  if (!config) {
    copyFeedback.value = '状态栏配置尚未加载';
    return;
  }
  copyFeedback.value = '正在复制…';
  copyFeedback.value = await copyText(config) ? '已复制配置' : '请选中配置手动复制';
}

function showTime(account) {
  if (!account.updated) return '等待首次更新';
  const clock = displayClock(account.updated);
  const label = account.failed ? '上次成功' : '已更新';
  return clock ? `${label} ${clock}` : h(account.updated);
}

function money(currency, value) {
  const signs = { CNY: '¥', USD: '$' };
  return `${signs[currency] || ''}${value}`;
}

function resetDisplay(value) {
  if (!value) return '未提供';
  const clock = displayClock(value);
  return clock || h(value);
}

function quotaMetric(label, value, reset) {
  return `<div class="metric">
    <div class="metric-label">${h(label)}</div><strong>${h(value)}%</strong>
    <div class="progress" role="progressbar" aria-label="${h(label)}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${h(value)}"><span style="width:${h(value)}%"></span></div>
    <small>${resetDisplay(reset)} 重置</small>
  </div>`;
}

const cardTones = { codex: 'dark', mimo: 'soft' };

function card(account) {
  const isCodex = account.provider === 'codex';
  const tone = cardTones[account.provider] || '';
  let metrics;
  let detail;
  if (isCodex) {
    const windows = Array.isArray(account.windows) ? account.windows : [];
    if (account.updated) {
      metrics = windows.map((window) => quotaMetric(
        `${window.label}剩余`, window.remaining, window.reset
      )).join('');
    } else if (account.failed || account.error) {
      metrics = `<div class="metric bad"><strong>暂无可用额度</strong><small>${h(account.error || '查询失败')}</small></div>`;
    } else {
      metrics = '<div class="metric bad"><strong>待授权</strong><small>从配置管理完成连接后查看额度</small></div>';
    }
    detail = `<div>套餐　${h(account.plan || '未填写')}</div><div>费用　${account.amount ? h(money(account.currency, account.amount) + ' / ' + account.cycle) : '未填写'}</div><div>续费日　${h(account.renewal || '未填写')}</div>`;
  } else {
    const balances = Array.isArray(account.balances) ? account.balances : [];
    const hint = account.failed ? (account.error || '查询失败') : '尚未完成查询';
    metrics = account.updated
      ? balances.map((balance) => `<div class="metric"><div class="metric-label">可用余额 · ${h(balance.currency)}</div><strong>${h(money(balance.currency, balance.value))}</strong></div>`).join('')
      : `<div class="metric bad"><strong>暂无可用余额</strong><small>${h(hint)}</small></div>`;
    detail = account.updated
      ? balances.map((balance) => `<div>${h(balance.description || '')}</div>`).join('')
      : '<div>暂无余额明细</div>';
  }
  if (account.updated && (account.failed || account.error)) {
    detail += `<div>${h(account.error || '刷新失败')} · 显示上次成功数据</div>`;
  }
  return `<article class="card ${tone}" data-account-id="${h(account.id)}">
    <div class="card-head"><div class="account">${glyph(account)}<h3>${h(account.name)}</h3></div>${status(account)}</div>
    <div class="metric-row">${metrics}</div>
    <div class="card-footer"><details><summary>查看明细</summary><div class="detail-list">${detail}</div></details><span>${showTime(account)}</span></div>
  </article>`;
}

function group(id, items) {
  if (!items.length) return '';
  return `<section aria-label="${providers[id].name}"><div class="section-title"><h2>${providers[id].name}</h2><span class="count">${items.length} 个账号</span></div><div class="cards">${items.map(card).join('')}</div></section>`;
}

function overview(items) {
  const codex = group('codex', items.filter((account) => account.provider === 'codex'));
  const balances = ['deepseek', 'mimo'].map((id) => group(id, items.filter((account) => account.provider === id))).join('');
  return `${codex}${balances ? `<div class="balance-groups">${balances}</div>` : ''}`;
}

function listRows(items) {
  return `<div class="list-wrap">
    <div class="table-head" aria-hidden="true"><span>账号名称</span><span class="secondary-cell">平台</span><span>连接状态</span><span class="secondary-cell">续费日／密钥</span><span>操作</span></div>
    <ul class="account-list">${items.map((account) => {
      const platform = providerName(account);
      const info = account.provider === 'codex' ? account.renewal || '未填写' : `•••• ${account.key_tail || ''}`;
      return `<li data-account-id="${h(account.id)}">
        <div class="account-line">
          <div class="account">${glyph(account)}<b>${h(account.name)}</b></div>
          <span class="secondary-cell muted">${h(platform)}</span>
          <div>${status(account)}</div>
          <span class="secondary-cell muted">${h(info)}</span>
          <div class="actions" aria-label="${h(account.name)}的操作">
            ${account.provider === 'codex' ? `<a class="button quiet" href="${h(href({ view: 'auth', id: account.id }))}" data-link>${account.connection === 'connected' ? '重新授权' : '去授权'}</a>` : ''}
            <a class="button" href="${h(href({ view: 'edit', id: account.id }))}" data-link>编辑</a>
            <button class="button quiet" data-remove="${h(account.id)}">删除</button>
          </div>
        </div>
        <details class="line-details"><summary>账号明细</summary><div class="detail-list muted"><div>平台　${h(platform)}</div><div>${account.provider === 'codex' ? '续费日' : '密钥'}　${h(info)}</div></div></details>
      </li>`;
    }).join('')}</ul>
  </div>`;
}

function renderResults() {
  const counter = workspace.querySelector('#count');
  if (!counter) return;
  if (accountsError) {
    counter.textContent = '';
    workspace.querySelector('#results').innerHTML =
      `<section class="empty"><h2>账号加载失败</h2><p>${h(accountsError)}</p><button class="button" data-retry>重新加载</button></section>`;
    return;
  }
  const items = visibleAccounts();
  counter.textContent = `${items.length} 个账号`;
  // 重渲染会重建 DOM：先按账号记录展开的明细，渲染后恢复。
  const expandedIds = new Set(
    [...workspace.querySelectorAll('#results details[open]')]
      .map(details => details.closest('[data-account-id]')?.dataset.accountId)
      .filter(Boolean)
  );
  let body;
  if (!items.length) {
    body = accounts.length
      ? '<section class="empty"><h2>没有匹配的订阅</h2><p>试试其他账号名称，或清除筛选条件。</p><button class="button" data-clear>清除条件</button></section>'
      : '<section class="empty"><h2>还没有订阅</h2><p>添加账号后，这里会显示额度与余额。</p><button class="button primary" data-add>添加第一条订阅</button></section>';
  } else {
    body = route.view === 'settings' ? listRows(items) : overview(items);
  }
  workspace.querySelector('#results').innerHTML = body;
  for (const id of expandedIds) {
    workspace
      .querySelectorAll(`[data-account-id="${CSS.escape(id)}"] details`)
      .forEach(details => { details.open = true; });
  }
}

function landing() {
  const settings = route.view === 'settings';
  const actions = `<div class="actions">${settings ? '' : '<button class="button" id="refresh">↻　立即刷新</button>'}<button class="button primary" data-add>＋　添加订阅</button></div>`;
  workspace.innerHTML = heading(
    settings ? '配置管理' : '订阅总览',
    settings ? '管理平台账号、连接凭据和刷新间隔。' : '查看各账号的剩余额度、可用余额和更新时间。',
    actions
  ) + toolbar() + `<div class="board">
    <div id="results"></div>
    ${settings ? `<section class="setting-row" aria-label="后台刷新">
      <div><h2>后台刷新</h2><p>服务器按此间隔在后台查询全部已连接账号，网页关闭后继续运行。</p><p class="muted" id="settings-note"></p></div>
      <label>刷新间隔<select class="field" id="refresh-interval">${refreshIntervalOptions()}</select></label>
    </section>${googleSettings()}` : ''}
  </div>`;
  renderResults();
  if (settings) {
    loadSettings();
    stopGooglePolling = startGooglePolling(workspace.querySelector('#google-settings'));
  }
}

function readAccount() {
  return accounts.find((account) => account.id === route.id);
}

function metadataFields(account) {
  return `<label class="control">套餐<input class="field" name="plan" value="${h(account?.plan)}" placeholder="例如 ChatGPT Pro" maxlength="60"></label>
    <label class="control">费用<input class="field" name="amount" type="number" min="0" step="0.01" value="${h(account?.amount)}" placeholder="0.00"></label>
    <label class="control">币种<select class="field" name="currency"><option value="USD" ${account?.currency === 'USD' ? 'selected' : ''}>USD</option><option value="CNY" ${account?.currency === 'CNY' ? 'selected' : ''}>CNY</option></select></label>
    <label class="control">续费周期<select class="field" name="cycle">${['每月', '每年', '其他'].map((cycle) => `<option ${cycle === account?.cycle ? 'selected' : ''}>${cycle}</option>`).join('')}</select></label>
    <label class="control">下次续费日<input class="field" name="renewal" type="date" value="${h(account?.renewal)}"></label>`;
}

function edit(draftName) {
  const account = readAccount();
  if (route.id && !account) {
    // 深链接的账号数据未到达时先显示占位，loadAccounts 完成后重渲染。
    if (!accountsLoaded) return loadingAccount();
    if (accountsError) return accountLoadError();
    return missingAccount();
  }
  const provider = account?.provider || route.provider;
  const isCodex = provider === 'codex';
  const canBindLocal = isCodex && !account;
  const credentialName = providers[provider]?.keyLabel || '';
  const hasKey = Boolean(account?.key_tail) || account?.connection === 'connected';
  const title = account ? '编辑订阅' : '添加订阅';
  let intro = hasKey ? '填写并验证新密钥后，系统会替换当前密钥。' : '填写密钥并验证连接后保存。';
  let connectionMethod = credentialName;
  let saveLabel = '验证并保存';
  if (isCodex) {
    intro = canBindLocal ? '本机绑定可留空账号名称，默认使用「本机 Codex」。' : '可修改账号名称和续费信息。';
    connectionMethod = canBindLocal ? '本机登录或官方设备码' : '官方设备码';
    saveLabel = canBindLocal ? '保存并去授权' : '保存修改';
  }
  workspace.innerHTML = backLink() + heading(title, account ? `${providers[provider]?.name || provider} · ${account.name}` : '选择平台和连接方式。')
    + `<div class="form-layout">
      <form class="panel" id="account-form" autocomplete="off">
        <h2>账号配置</h2>
        <p class="intro">${intro}</p>
        <div class="form-fields">
          <label class="control">平台<select class="field" name="provider" aria-label="平台" ${account ? 'disabled' : ''}>${platformOptions(provider)}</select></label>
          <label class="control">账号名称<input class="field" name="name" value="${h(draftName ?? account?.name)}" placeholder="自定名称" maxlength="50" ${canBindLocal ? '' : 'required'}></label>
          ${isCodex ? metadataFields(account) : `<label class="control full">${hasKey ? '新 ' : ''}${credentialName}<input class="field" name="key" type="password" placeholder="${hasKey ? '输入新密钥以替换' : '输入用于查询余额的密钥'}" maxlength="240" ${hasKey ? '' : 'required'}><small>${hasKey ? '留空可保留当前连接。' : '验证并保存后仅显示末四位。'}</small></label>`}
        </div>
        <div id="form-feedback" class="feedback" role="status" hidden></div>
        <div class="form-actions">
          <button class="button ${canBindLocal ? '' : 'primary'}" type="submit">${saveLabel}</button>
          ${canBindLocal ? '<button class="button primary" type="submit" data-bind-local>一键绑定本机已登录 Codex</button>' : ''}
          <a class="button" href="${h(href({ view: 'settings', ...settingsFilters }))}" data-back>取消</a>
        </div>
      </form>
      <aside class="panel side" aria-label="当前连接">
        <h2>${hasKey ? '当前连接' : '连接方式'}</h2>
        <dl class="specimen"><dt>平台</dt><dd>${h(providers[provider]?.name || provider)}</dd>
          ${hasKey ? `${account?.key_tail ? `<dt>已保存密钥</dt><dd>•••• ${h(account.key_tail)}</dd>` : ''}<dt>连接状态</dt><dd>${status(account)}</dd><dt>更新时间</dt><dd>${showTime(account)}</dd>`
            : `<dt>连接方式</dt><dd>${connectionMethod}</dd><dt>连接状态</dt><dd>待连接</dd>`}
        </dl>
      </aside>
    </div>`;
}

function missingAccount() {
  workspace.innerHTML = backLink() + heading('找不到这条订阅', '返回配置管理查看当前账号。');
}

function loadingAccount() {
  workspace.innerHTML = backLink() + heading('正在载入账号', '稍候片刻。');
}

function accountLoadError() {
  workspace.innerHTML = backLink() + heading('账号加载失败', accountsError || '请稍后重试。');
}

function authorization() {
  const account = readAccount();
  if (!account || account.provider !== 'codex') return missingAccount();
  // 服务端可能有进行中的授权会话：先显示检查中，首次轮询结果到达后才渲染操作，
  // 避免刷新后的短暂窗口内误点「开始授权」把进行中的设备码顶掉。
  workspace.innerHTML = heading(
    '连接 Codex 账号',
    `${account.name} · 按官方流程授权后即可查询额度。`,
    `<a class="button" href="${h(href({ view: 'settings', ...settingsFilters }))}" data-back>←　返回配置</a>`
  ) + '<section class="panel auth"><div class="auth-status"><p>正在检查授权状态…</p></div></section>';
  pollAuthorization(account);
}

let authTimer = null;
let lastAuthSignature = null;

function stopAuthPolling() {
  if (authTimer) { clearInterval(authTimer); authTimer = null; }
  lastAuthSignature = null;  // 离开授权视图后允许重新渲染。
}

function pollAuthorization(account) {
  stopAuthPolling();
  const tick = async () => {
    if (route.view !== 'auth' || route.id !== account.id) { stopAuthPolling(); return; }
    try {
      const payload = await apiFetch(`/api/accounts/${encodeURIComponent(account.id)}/device`);
      if (!authTimer || route.view !== 'auth' || route.id !== account.id) return;
      const device = payload.device || { status: 'idle' };
      if (device.status === 'connected' && account.connection !== 'connected') {
        // 授权刚完成：停止轮询，拉取最新账号数据后渲染一次。
        stopAuthPolling();
        await loadAccounts();
        // 数据拉取期间用户可能已导航；渲染前重新核对当前视图。
        if (route.view === 'auth' && route.id === account.id) {
          const fresh = readAccount();
          renderAuthorization(fresh || account, device);
        }
        return;
      }
      renderAuthorization(account, device);
    } catch (error) {
      if (!authTimer || route.view !== 'auth' || route.id !== account.id) return;
      renderAuthorization(account, { status: 'idle', error: error.message });
    }
  };
  authTimer = setInterval(tick, 1200);
  tick();
}

function renderAuthorization(account, device) {
  const state = device.status || 'idle';
  const isConnected = state === 'connected' || (state === 'idle' && account.connection === 'connected');
  // 状态未变化时跳过重渲染，保住用户正在操作的键盘焦点。
  const signature = JSON.stringify([account.id, account.name, account.connection, state, device.user_code, device.error || '']);
  if (signature === lastAuthSignature) return;
  lastAuthSignature = signature;
  let content;
  if (isConnected) {
    content = `<div class="feedback" role="status">连接成功 · 这个账号已可刷新额度。</div>
      <div class="form-actions"><a class="button primary" href="${h(href({ view: 'settings', ...settingsFilters }))}" data-back>返回配置管理</a></div>`;
  } else if (state === 'expired') {
    content = `<div class="feedback error" role="status">设备码已过期。请重新获取后继续。</div>
      <div class="form-actions"><button class="button primary" data-auth="start">重新获取设备码</button></div>`;
  } else if (state === 'waiting') {
    content = `<div class="code-box"><div class="code-head"><span class="muted">一次性设备码</span><span class="muted">有效期 15 分钟</span></div>
      <div class="code-row"><code class="code-value">${h(device.user_code || '')}</code><button class="button" data-auth="copy">复制</button></div></div>
      <div class="feedback" role="status">等待您在官方页面完成授权</div>
      <div class="form-actions"><a class="button primary" href="https://auth.openai.com/codex/device" target="_blank" rel="noopener noreferrer">打开 OpenAI 授权页 ↗</a><button class="button" data-auth="check">我已完成授权</button></div>`;
  } else if (state === 'failed') {
    content = `<div class="feedback error" role="status">${h(device.error || '授权未完成。')}</div>
      <div class="form-actions"><button class="button primary" data-auth="start">重新获取设备码</button></div>`;
  } else {
    content = `<div class="feedback" role="status">这个账号尚未连接。获取一次性设备码后，在 OpenAI 官方页面完成授权。</div>
      <div class="form-actions"><button class="button primary" data-auth="start">开始授权</button></div>`;
  }
  workspace.innerHTML = backLink() + heading('连接 Codex 账号', account.name)
    + `<div class="form-layout"><section class="panel"><h2>使用设备码授权</h2><p class="intro">登录 OpenAI 后，输入设备码以连接此账号。</p>${content}</section>
      <aside class="panel side"><h2>授权步骤</h2><ol class="steps"><li>打开 OpenAI 官方页面。</li><li>登录您想绑定的 Codex 账号并输入设备码。</li><li>返回此页查看连接状态。</li></ol></aside>
    </div>`;
}

function render() {
  stopAuthPolling();
  stopGooglePolling?.();
  stopGooglePolling = null;
  const active = route.view === 'overview' ? 'overview' : 'settings';
  document.querySelectorAll('nav a').forEach((link) => {
    if (link.dataset.page === active) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  });
  if (route.view === 'edit') return edit();
  if (route.view === 'auth') return authorization();
  landing();
}

function applyFilters() {
  const platform = workspace.querySelector('#platform-filter').value;
  const q = workspace.querySelector('#search').value;
  const next = { view: route.view, platform, q };
  history.replaceState(null, '', href(next));
  route = readRoute();
  if (route.view === 'settings') settingsFilters = { platform, q };
  renderResults();
}

function showDelete(id, trigger) {
  const account = accounts.find((item) => item.id === id);
  if (!account) return;
  cancellingFocus = trigger;
  confirmDialog.innerHTML = `<form method="dialog">
    <h2 id="confirm-title">删除订阅配置？</h2>
    <p>确认删除「${h(account.name)}」（${h(providerName(account))}）。看板将清除此条凭据和缓存，并停止查询。</p>
    <div class="form-actions"><button class="button" value="cancel" autofocus>取消</button><button class="button delete" value="${h(account.id)}">确认删除</button></div>
  </form>`;
  confirmDialog.returnValue = 'cancel';
  confirmDialog.showModal();
}

confirmDialog.addEventListener('close', async () => {
  const deleted = accounts.find((account) => account.id === confirmDialog.returnValue);
  if (!deleted) {
    cancellingFocus?.focus();
    return;
  }
  try {
    await apiFetch(`/api/accounts/${encodeURIComponent(deleted.id)}`, { method: 'DELETE' });
    announce(`已删除 ${deleted.name}`);
    await loadAccounts();
    workspace.querySelector('#search')?.focus();
  } catch (error) {
    announce(`删除失败：${error.message}`);
    cancellingFocus?.focus();
  }
});

async function refreshNow(trigger) {
  if (refreshInFlight) return;
  refreshInFlight = true;
  const label = trigger.textContent;
  trigger.disabled = true;
  trigger.textContent = '正在刷新…';
  // 整轮刷新期间并行轮询数据：先完成的账号先在页面上呈现。
  const poller = setInterval(() => { loadAccounts(); }, 600);
  try {
    await apiFetch('/api/refresh', { method: 'POST' });
    clearInterval(poller);
    await loadAccounts();
    announce('刷新完成');
  } catch (error) {
    clearInterval(poller);
    announce(`刷新失败：${error.message}`);
  } finally {
    refreshInFlight = false;
    trigger.disabled = false;
    trigger.textContent = label;
  }
}

document.addEventListener('click', (event) => {
  const target = event.target.closest('button, a');
  if (!target || (target.tagName === 'A' && (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey))) return;
  if (target.hasAttribute('data-page') || target.hasAttribute('data-link') || target.hasAttribute('data-back')) {
    event.preventDefault();
    const next = Object.fromEntries(new URL(target.href).searchParams);
    navigate(next);
  } else if (target.hasAttribute('data-add')) {
    navigate({ view: 'edit' });
  } else if (target.hasAttribute('data-clear')) {
    workspace.querySelector('#search').value = '';
    workspace.querySelector('#platform-filter').value = '';
    applyFilters();
    workspace.querySelector('#search').focus();
  } else if (target.hasAttribute('data-retry')) {
    loadAccounts();
  } else if (target.dataset.auth) {
    handleAuthAction(target.dataset.auth, target);
  } else if (target.dataset.remove) {
    showDelete(target.dataset.remove, target);
  } else if (target.id === 'refresh') {
    refreshNow(target);
  }
});

async function handleAuthAction(action, trigger) {
  const account = readAccount();
  if (!account) return;
  if (action === 'copy') {
    if (await copyText(workspace.querySelector('.code-value')?.textContent || '')) trigger.textContent = '已复制';
    else announce('请选中设备码复制');
    return;
  }
  trigger.disabled = true;
  try {
    const payload = await apiFetch(
      `/api/accounts/${encodeURIComponent(account.id)}/device/${action}`, { method: 'POST' }
    );
    const device = payload.device || { status: 'idle' };
    const stillOnAuth = () => route.view === 'auth' && route.id === account.id;
    if (device.status === 'connected' && account.connection !== 'connected') {
      await loadAccounts();
      // 数据拉取期间用户可能已导航；渲染前重新核对当前视图。
      if (stillOnAuth()) {
        const fresh = readAccount();
        renderAuthorization(fresh || account, device);
      }
    } else if (stillOnAuth()) {
      renderAuthorization(account, device);
    }
    if (action === 'check' && device.status !== 'connected' && stillOnAuth()) {
      pollAuthorization(account);
    }
  } catch (error) {
    announce(error.message);
  } finally {
    trigger.disabled = false;
  }
}

workspace.addEventListener('input', (event) => {
  if (event.target.id === 'search') applyFilters();
});
workspace.addEventListener('change', (event) => {
  if (event.target.id === 'platform-filter') applyFilters();
  if (event.target.id === 'refresh-interval') {
    applyRefreshInterval(Number(event.target.value));
    return;
  }
  const form = event.target.closest('#account-form');
  if (form && event.target.name === 'provider') {
    route.provider = event.target.value;
    history.replaceState(null, '', href(route));
    edit(form.elements.name.value);
    workspace.querySelector('[name="provider"]').focus();
  }
});
workspace.addEventListener('submit', async (event) => {
  if (event.target.id !== 'account-form') return;
  event.preventDefault();
  const form = event.target;
  const input = new FormData(form);
  const previous = readAccount();
  const provider = previous?.provider || route.provider;
  const submitter = event.submitter;
  const localBind = submitter?.hasAttribute('data-bind-local');
  const name = input.get('name').trim();
  const key = (input.get('key') || '').trim();
  const feedback = form.querySelector('#form-feedback');
  const submitButtons = [...form.querySelectorAll('button[type=submit]')];

  if (!name && !localBind) {
    feedback.className = 'feedback error';
    feedback.textContent = '请填写账号名称。';
    feedback.hidden = false;
    form.elements.name.focus();
    return;
  }

  const payload = { provider, name };
  if (localBind) payload.connection_method = 'local';
  if (provider === 'codex') {
    for (const field of ['plan', 'amount', 'currency', 'cycle', 'renewal']) {
      payload[field] = (input.get(field) || '').trim();
    }
  } else if (key || !previous) {
    payload.key = key;
  }

  feedback.hidden = true;
  submitButtons.forEach(button => { button.disabled = true; });
  const submitLabel = submitter?.textContent;
  if (localBind) submitter.textContent = '正在绑定…';
  try {
    const result = await apiFetch(previous ? `/api/accounts/${encodeURIComponent(previous.id)}` : '/api/accounts', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    announce(localBind ? '已绑定本机 Codex' : '已保存订阅配置');
    await loadAccounts();
    if (!form.isConnected) return;
    if (!localBind && !previous && provider === 'codex' && result.account?.id) {
      navigate({ view: 'auth', id: result.account.id });
    } else {
      navigate({ view: 'settings', ...settingsFilters });
    }
  } catch (error) {
    feedback.className = 'feedback error';
    feedback.textContent = `${localBind ? '绑定失败' : '保存失败'}：${error.message}`;
    feedback.hidden = false;
  } finally {
    submitButtons.forEach(button => { button.disabled = false; });
    if (localBind) submitter.textContent = submitLabel;
  }
});

window.addEventListener('popstate', () => {
  route = readRoute();
  if (route.view === 'settings') settingsFilters = { platform: route.platform, q: route.q };
  render();
});

render();
loadAccounts();
