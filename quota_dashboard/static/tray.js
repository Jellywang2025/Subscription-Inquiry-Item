'use strict';

const providers = new Map([['codex', 'Codex'], ['deepseek', 'DeepSeek'], ['mimo', 'MiMo']]);
const currencySigns = new Map([['CNY', '¥'], ['USD', '$']]);
const managementUrl = new URL('/?view=settings', location.origin).href;
const officialLinks = new Map([
  ['https://one.google.com/ai/activity', 'Google One AI 积分'],
  ['https://gemini.google.com/', 'Gemini Apps 用量'],
]);
const clock = new Intl.DateTimeFormat('zh-CN', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
const date = new Intl.DateTimeFormat('zh-CN', { year: 'numeric', month: 'numeric', day: 'numeric' });
const number = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 });
const cardList = document.getElementById('cards');
const cardTemplate = document.getElementById('card-template');
const refreshButton = document.getElementById('refresh');
const syncTime = document.getElementById('sync-time');
const notice = document.getElementById('refresh-notice');

let accounts = [];
let snapshot = null;
let accountsUnavailable = false;
let snapshotIssue = '';
let expandedId;
let pendingCache;
let rereadCache = false;
let pendingRefresh;

function node(tag, className, text = '') {
  const element = document.createElement(tag);
  element.className = className;
  element.textContent = text;
  return element;
}

function validTime(value) {
  return typeof value === 'string' ? Date.parse(value) : NaN;
}

function timeText(value, showDate = true) {
  const timestamp = validTime(value);
  if (!Number.isFinite(timestamp)) return '未提供';
  const time = clock.format(timestamp);
  return showDate ? `${date.format(timestamp)} ${time}` : time;
}

function money(currency, value) {
  const sign = currencySigns.get(currency);
  return sign ? `${sign}${value}` : [currency, value].filter(Boolean).join(' ');
}

function detail(label, value, emphasis = false) {
  const row = node('div', 'detail-row');
  row.append(node('span', 'detail-label', label), node('span', emphasis ? 'detail-value emphasis' : 'detail-value', value));
  return row;
}

function quotaMetric(label, remaining, isGoogle = false, value = '暂不可用') {
  const row = node('span', isGoogle ? 'metric google-metric' : 'metric');
  row.append(node('span', 'metric-label', label));
  if (Number.isFinite(remaining)) {
    const percent = Math.max(0, Math.min(100, remaining));
    row.classList.toggle('low', percent <= 35);
    const track = node('span', 'track');
    track.setAttribute('aria-hidden', 'true');
    const fill = node('span', 'fill');
    fill.style.width = `${percent}%`;
    track.append(fill);
    row.append(track, node('span', 'metric-value', percent > 0 && percent < 0.01 ? '<0.01%' : `${number.format(percent)}%`));
  } else {
    row.append(node('span', 'metric-value metric-text', value));
  }
  return row;
}

function setExpanded(card, expanded) {
  card.dataset.expanded = String(expanded);
  card.querySelector('.summary').setAttribute('aria-expanded', String(expanded));
  card.querySelector('.details').hidden = !expanded;
}

function makeCard(id, platform, name, summary, { metrics = [], details = [], issue = '', balance = false } = {}) {
  const card = cardTemplate.content.firstElementChild.cloneNode(true);
  card.dataset.account = id;
  card.querySelector('.provider').textContent = platform;
  const nameNode = card.querySelector('.name');
  nameNode.textContent = name;
  nameNode.title = name;
  nameNode.hidden = !name;
  const summaryNode = card.querySelector('.summary-value');
  summaryNode.textContent = summary;
  summaryNode.title = summary;
  summaryNode.classList.toggle('amount', balance);
  const metricsNode = card.querySelector('.metrics');
  metricsNode.hidden = !metrics.length;
  metricsNode.append(...metrics);
  const issueNode = card.querySelector('.card-notice');
  issueNode.hidden = !issue;
  issueNode.textContent = issue;
  card.querySelector('.detail-list').append(...details);
  setExpanded(card, id === expandedId);
  return card;
}

function codexCard(id, account, issue) {
  const windows = Array.isArray(account.windows) ? account.windows : [];
  const label = entry => entry.label?.replace(/窗口$/, '') || '额度';
  const metrics = windows.map(entry => quotaMetric(label(entry), entry.remaining));
  const details = windows.map(entry => detail(`${label(entry)}重置`, timeText(entry.reset), true));
  const cost = account.amount ? [money(account.currency, account.amount), account.cycle].filter(Boolean).join(' / ') : '';
  const plan = [account.plan, cost].filter(Boolean).join(' · ');
  details.push(detail('订阅套餐', plan || '未填写'), detail('下次续费', account.renewal || '未填写'));
  if (account.updated) details.push(detail(issue ? '上次成功时间' : '更新时间', timeText(account.updated)));
  let summary = '待连接';
  if (windows.length) summary = '剩余额度';
  else if (account.connection === 'connected') summary = '暂无额度';
  return makeCard(id, 'Codex', account.name, summary, { metrics, details, issue });
}

function balanceCard(id, platform, account, issue) {
  const balances = Array.isArray(account.balances) ? account.balances : [];
  const amounts = balances.map(({ currency, value }) => money(currency, value));
  const details = [];
  for (const [index, balance] of balances.entries()) {
    if (balances.length > 1) details.push(detail('可用余额', amounts[index], true));
    for (const [lineIndex, line] of (balance.description || '').split(' · ').entries()) {
      if (!line) continue;
      const separator = line.indexOf(' ');
      if (separator === -1) {
        details.push(node('div', 'detail-label', line));
      } else {
        details.push(detail(line.slice(0, separator), line.slice(separator + 1), lineIndex === 0));
      }
    }
  }
  details.push(detail(issue ? '上次成功时间' : '更新时间', account.updated ? timeText(account.updated) : '尚未更新'));
  return makeCard(id, platform, account.name, amounts.join(' · ') || '暂无余额', { details, issue, balance: amounts.length > 0 });
}

function googleBuckets(payload) {
  // 快照接口可同时提供桶列表和按官方 ID 键控的 quota。
  const buckets = payload?.buckets ?? payload?.quota;
  const entries = Array.isArray(buckets) ? buckets.map(bucket => [bucket?.id, bucket]) : Object.entries(buckets || {});
  return entries.filter(([id, bucket]) => typeof id === 'string' && id && bucket && typeof bucket === 'object');
}

function googleLinks(links) {
  const urls = Object.values(links || {}).map(link => typeof link === 'string' ? link : link?.url || link?.href);
  const targets = new Set([...urls.filter(url => officialLinks.has(url)), ...officialLinks.keys()]);
  const group = node('div', 'external-links');
  for (const url of targets) {
    const button = node('button', 'external-link');
    button.type = 'button';
    button.append(node('span', '', officialLinks.get(url)), node('span', 'external-action', '官方查看 ↗'));
    button.addEventListener('click', () => openExternal(url));
    group.append(button);
  }
  return group;
}

function googleReset(bucket, observedAt) {
  if (bucket.reset_time) return timeText(bucket.reset_time);
  if (!Number.isFinite(bucket.reset_in_seconds)) return '未提供';
  const timestamp = validTime(observedAt) + bucket.reset_in_seconds * 1000;
  const reset = new Date(timestamp);
  return Number.isFinite(reset.getTime()) ? timeText(reset.toISOString()) : '未提供';
}

function googleCard(payload) {
  const buckets = googleBuckets(payload);
  const ready = payload?.state === 'ready' && buckets.length > 0;
  let summary = '暂无快照';
  const metrics = [];
  const details = [];
  if (ready) {
    summary = `快照 ${timeText(payload.observed_at, false)}`;
    for (const [id, bucket] of buckets) {
      const label = bucket.label || id;
      const remaining = Number.isFinite(bucket.remaining_fraction) ? bucket.remaining_fraction * 100 : undefined;
      const amount = Number.isFinite(bucket.remaining_amount) ? number.format(bucket.remaining_amount) : '暂不可用';
      metrics.push(quotaMetric(label, bucket.disabled ? undefined : remaining, true, bucket.disabled ? '已停用' : amount));
      details.push(detail(`${label} 重置`, googleReset(bucket, payload.observed_at), true));
      if (!bucket.disabled && Number.isFinite(remaining) && Number.isFinite(bucket.remaining_amount)) {
        details.push(detail(`${label} 剩余量`, amount));
      }
    }
    details.push(detail('数据来源', 'Antigravity CLI 状态栏快照'), detail('快照接收时间', timeText(payload.observed_at)));
  } else if (payload?.state === 'invalid') {
    summary = '快照暂不可读';
  }
  if (!ready) details.push(node('div', 'detail-label', `${summary}，可前往官方页面查看。`));
  details.push(googleLinks(payload?.official_links));
  return makeCard('google', 'Google AI', 'Antigravity', summary, { metrics, details, issue: snapshotIssue });
}

function render() {
  const visibleAccounts = accounts.filter(account => providers.has(account?.provider));
  const expandedAccountRemoved = expandedId?.startsWith('account:')
    && !visibleAccounts.some(account => `account:${account.id}` === expandedId);
  if (expandedId === undefined || expandedAccountRemoved) {
    const firstCodex = visibleAccounts.find(account => account.provider === 'codex');
    expandedId = firstCodex ? `account:${firstCodex.id}` : undefined;
  }
  const cards = visibleAccounts.map(account => {
    const id = `account:${account.id}`;
    const issue = account.error || (account.failed ? '刷新失败，请稍后重试。' : '');
    return account.provider === 'codex' ? codexCard(id, account, issue) : balanceCard(id, providers.get(account.provider), account, issue);
  });

  if (accountsUnavailable || !cards.length) {
    const empty = node('p', 'empty', accountsUnavailable ? '暂时无法读取账号。' : '尚未配置订阅账号。');
    if (!accountsUnavailable) {
      const manage = node('button', 'empty-action', '前往配置管理');
      manage.type = 'button';
      manage.addEventListener('click', () => openExternal(managementUrl));
      empty.append(manage);
    }
    cards.unshift(empty);
  }
  cards.push(googleCard(snapshot));

  const focusedCard = document.activeElement.closest('.card');
  const focusedIndex = focusedCard ? [...focusedCard.querySelectorAll('button')].indexOf(document.activeElement) : -1;
  const scrollTop = cardList.scrollTop;
  cardList.replaceChildren(...cards);
  if (focusedIndex >= 0) {
    cards.find(card => card.dataset.account === focusedCard.dataset.account)
      ?.querySelectorAll('button')[focusedIndex]?.focus({ preventScroll: true });
  }
  cardList.scrollTo({ top: scrollTop, behavior: 'instant' });
  cardList.setAttribute('aria-busy', 'false');

  const updated = accounts.reduce((latest, account) => Math.max(latest, validTime(account.updated) || 0), 0);
  syncTime.textContent = updated ? `${clock.format(updated)} 更新` : '尚未同步';
  syncTime.title = updated ? `最近同步 ${timeText(new Date(updated).toISOString())}` : '尚未同步';
}

async function request(path, options = {}) {
  const response = await fetch(path, { cache: 'no-store', ...options });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

async function loadCache() {
  const [accountResult, snapshotResult] = await Promise.allSettled([
    request('/api/accounts', { signal: AbortSignal.timeout(5000) }),
    fetch('/api/google/snapshot', { cache: 'no-store', signal: AbortSignal.timeout(5000) }).then(response => {
      if (response.status === 404) return null;
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return response.json();
    }),
  ]);
  const nextAccounts = accountResult.status === 'fulfilled' ? accountResult.value?.accounts : null;
  accountsUnavailable = !Array.isArray(nextAccounts);
  if (!accountsUnavailable) accounts = nextAccounts;
  if (snapshotResult.status === 'rejected') {
    snapshotIssue = '快照读取失败，请稍后重试。';
  } else if (snapshotResult.value?.state === 'invalid' && snapshot?.state === 'ready') {
    snapshotIssue = '快照暂不可读，显示上次接收的数据。';
  } else {
    snapshot = snapshotResult.value;
    snapshotIssue = '';
  }
  render();
}

function showNotice(message) {
  notice.textContent = message;
  notice.hidden = false;
}

function showCacheError() {
  if (cardList.getAttribute('aria-busy') === 'true') syncTime.textContent = '尚未同步';
  cardList.setAttribute('aria-busy', 'false');
  showNotice('读取缓存失败，请稍后重试。');
}

function showRefreshFailure() {
  showNotice('刷新失败，请稍后重试。');
}

function reloadCache(forReopen = false) {
  if (pendingCache) {
    // 展开时可能已经有旧读取在途，待其结束后合并执行一次更新的读取。
    if (forReopen) rereadCache = true;
    return pendingCache;
  }
  pendingCache = (async () => {
    do {
      rereadCache = false;
      await loadCache().catch(showCacheError);
    } while (rereadCache);
  })().finally(() => {
    pendingCache = null;
  });
  return pendingCache;
}

function refreshTray() {
  if (pendingRefresh) return pendingRefresh;
  pendingRefresh = (async () => {
    let status = 0;
    try {
      await initialLoad;
      refreshButton.disabled = true;
      refreshButton.setAttribute('aria-busy', 'true');
      refreshButton.setAttribute('aria-label', '刷新中');
      notice.hidden = true;
      try {
        const response = await fetch('/api/refresh', { method: 'POST', cache: 'no-store', signal: AbortSignal.timeout(30000) });
        status = response.status;
      } catch {
        // 网络失败没有 HTTP 状态，保留 0 供宿主回执。
      }
      if (status !== 200) showRefreshFailure();
      // 先等已有缓存读取结束，再读取本次手动刷新写回的数据。
      await pendingCache;
      await reloadCache();
    } catch {
      showCacheError();
    } finally {
      refreshButton.disabled = false;
      refreshButton.removeAttribute('aria-busy');
      refreshButton.setAttribute('aria-label', '立即刷新');
      pendingRefresh = null;
    }
    return status;
  })();
  return pendingRefresh;
}

function postToHost(message) {
  const host = window.chrome?.webview;
  try {
    if (typeof host?.postMessage !== 'function') return false;
    host.postMessage(message);
    return true;
  } catch {
    return false;
  }
}

function openExternal(url) {
  if (!postToHost({ type: 'openExternal', url })) window.open(url, '_blank', 'noopener');
}

cardList.addEventListener('click', event => {
  const summary = event.target.closest('.summary');
  if (!summary) return;
  const card = summary.closest('.card');
  const wasExpanded = card.dataset.expanded === 'true';
  const previous = cardList.querySelector('.card[data-expanded="true"]');
  if (previous) setExpanded(previous, false);
  expandedId = wasExpanded ? null : card.dataset.account;
  if (!wasExpanded) setExpanded(card, true);
});
document.getElementById('manage').addEventListener('click', () => openExternal(managementUrl));
refreshButton.addEventListener('click', refreshTray);

// 原生菜单与顶栏共用刷新请求，其请求 ID 用于回传 HTTP 状态。
window.refreshTray = refreshTray;
window.chrome?.webview?.addEventListener?.('message', event => {
  if (event.data?.type !== 'refresh') return;
  const { id } = event.data;
  const result = refreshTray();
  if (typeof id === 'string') result.then(status => postToHost({ type: 'refresh-complete', id, status }));
});

document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible') reloadCache(!window.chrome?.webview);
});

const initialLoad = reloadCache().then(() => {
  refreshButton.disabled = false;
  postToHost({ type: 'ready' });
});
