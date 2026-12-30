'use strict';
let state = null;
let changing = false;
const inbox = { folder: 'all', category: '', items: [], loaded: false, initialized: false, selected: null, detailSequence: 0, returnFocus: null };
const manualSelection = new Set();
const addSubscriberSources = new Set();
let manualBatch = null, manualTargetSignature = '';
let searchOffset = 0, searchQuery = null, searchBusy = false, filtersLoaded = false;

const el = id => document.getElementById(id);
const titles = {
  overview: '投递中心',
  workbench: '校园通知工作台',
  access: '订阅邮箱管理',
  notices: '通知收件箱',
  connect: '发信与采集',
};

async function api(path, data) {
  const response = await fetch(path, {
    method: data === undefined ? 'GET' : 'POST',
    credentials: 'same-origin',
    headers: data === undefined ? {} : { 'Content-Type': 'application/json' },
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  const value = await response.json();
  if (!response.ok) {
    if (response.status === 401 && path !== '/api/login') showLogin();
    throw new Error(value.error || '请求失败');
  }
  return value;
}

function toast(text, error = false) {
  const box = el('notice');
  box.textContent = text;
  box.classList.toggle('error', error);
  box.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { box.hidden = true; }, 6500);
}

function showLogin() {
  el('login').hidden = false;
  el('shell').hidden = true;
}

function view(name) {
  if (!Object.hasOwn(titles, name)) return;
  const workbench = name === 'workbench';
  document.body.classList.toggle('inbox-mode', name === 'notices');
  if (name !== 'notices') closeCompose(false);
  document.body.classList.toggle('workbench-mode', workbench);
  if (!workbench) setWorkbenchFocus(false);
  if (name === 'notices') {
    loadSearchFilters();
    if (state && !inbox.loaded) runSearch();
  }
  for (const section of document.querySelectorAll('.view')) section.hidden = section.id !== name;
  for (const button of document.querySelectorAll('.nav')) {
    const active = button.dataset.view === name;
    button.classList.toggle('active', active);
    if (active) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  }
  el('view-title').textContent = titles[name];
  if (workbench && !el('radar-frame').getAttribute('src')) el('radar-frame').src = '/workbench/';
}

function node(tag, text, cls) {
  const n = document.createElement(tag);
  if (text !== undefined) n.textContent = text;
  if (cls) n.className = cls;
  return n;
}

function safeLink(url) {
  try {
    const p = new URL(url);
    return ['http:', 'https:'].includes(p.protocol) ? p.href : '#';
  } catch {
    return '#';
  }
}

function status(id, text, good) {
  el(id).textContent = text;
  el(id).classList.toggle('good', !!good);
}

function render() {
  const s = state;
  el('services-start').disabled = !!s.services?.starting;
  el('services-start').textContent = s.services?.starting ? '正在启动…' : '一键启动 / 修复';
  el('services-message').textContent =
    s.services?.error ||
    (s.services?.starting
      ? '正在启动通知工作台与采集服务…'
      : s.services?.collector_running
      ? '采集调度运行中；配置好 SMTP 后即可自动发信。'
      : '点击一键启动可补齐采集调度与通知工作台。');

  el('metric-notices').textContent = s.radar.count.toLocaleString();
  el('inbox-health').textContent = '本地档案 · ' + s.radar.count.toLocaleString() + ' 条';
  const counts = s.subscriber_counts || { total: 0, enabled: 0, departments: 0 };
  el('metric-subscribers').textContent = String(counts.enabled || 0);
  el('metric-subscribers-sub').textContent = `共 ${counts.total || 0} 个邮箱 · 启用 ${counts.enabled || 0} 个`;
  el('metric-depts').textContent = String(counts.departments || 0);
  el('metric-sent').textContent = s.stats.sent || 0;

  const pending = (s.stats.queued || 0) + (s.stats.failed || 0), uncertain = s.stats.uncertain || 0;
  let pendingText = `待发 ${pending} 封${uncertain ? ` · 结果不确定 ${uncertain} 封（不重发）` : ''}`;
  if (s.push_preferences?.email_push_paused) pendingText += ' · 自动推送已暂停';
  el('metric-pending').textContent = pendingText;

  status('smtp-status', s.connection.message, s.connection.connected);
  status('model-status', s.model_ready ? '已配置' : '未配置（可选）', s.model_ready);
  status('radar-status', s.radar.ready ? '数据库可用' : '数据库不可用', s.radar.ready);
  el('last-delivery').textContent = s.last_delivery ? s.last_delivery.replace('T', ' ') : '暂无';

  el('smtp-diag-badge').textContent = s.connection.connected ? 'SMTP 已就绪' : '未就绪';
  el('smtp-diag-badge').className = 'badge ' + (s.connection.connected ? 'ok' : 'warn');
  el('smtp-diag-message').textContent = s.connection.message;
  el('usage-text').textContent = `DeepSeek 累计输入 ${s.usage.input_tokens.toLocaleString()} token / 输出 ${s.usage.output_tokens.toLocaleString()} token。`;

  renderManualTargets();
  const crawl = s.crawl_status;
  el('overview-schedule').textContent = `${s.radar.count.toLocaleString()} 条公开通知已归档 · 每 ${s.crawl_minutes} 分钟采集${crawl?.next_run ? ' · 下次预计 ' + crawl.next_run.replace('T', ' ') : ''}`;
  renderCrawlStatus(crawl);

  const list = el('activity-list');
  list.replaceChildren();
  list.className = s.activity.length ? '' : 'empty';
  const kinds = {
    configuration: '设置更新',
    subscribe: '学生订阅',
    unsubscribe: '学生退订',
    verification_code: '发送验证码',
    verification_error: '验证异常',
    smtp_test: '测试邮件',
    manual_push: '手动推送',
    push_sent: '邮件已发',
    push_failed: '发送失败',
    push_uncertain: '结果不确定',
    push_error: '投递异常',
  };
  if (!s.activity.length) list.textContent = '配置 SMTP 发信邮箱并添加订阅者后，运行记录将在这里显示。';
  for (const a of s.activity) {
    const row = node('div', undefined, 'activity-item');
    row.append(node('time', a.at.replace('T', ' ')), node('span', kinds[a.kind] || a.kind, 'kind'), node('span', a.detail));
    list.append(row);
  }
}

function renderAddSourcePicker() {
  const box = el('sub-add-sources');
  if (!box || !state) return;
  box.replaceChildren();
  for (const src of state.sources_catalog || []) {
    const label = node('label', undefined, 'dept-mini-item');
    const cb = node('input');
    cb.type = 'checkbox';
    cb.value = src.name;
    cb.checked = addSubscriberSources.has(src.name);
    cb.addEventListener('change', () => {
      if (cb.checked) addSubscriberSources.add(src.name);
      else addSubscriberSources.delete(src.name);
    });
    label.append(cb, node('span', src.name));
    box.append(label);
  }
}

function renderSubscribers() {
  const box = el('subscriber-list');
  if (!box || !state) return;
  const keyword = (el('sub-filter')?.value || '').trim().toLowerCase();
  const list = state.subscribers || [];
  el('sub-count-chip').textContent = `${list.length} 人`;
  const filtered = list.filter(item =>
    !keyword ||
    item.email.toLowerCase().includes(keyword) ||
    (item.label || '').toLowerCase().includes(keyword) ||
    (item.sources || []).some(s => s.toLowerCase().includes(keyword))
  );
  box.replaceChildren();
  if (!filtered.length) {
    box.append(node('div', list.length ? '没有匹配的订阅邮箱。' : '暂无学生订阅邮箱；可分享 /subscribe 页面让学生自主订阅，或在左侧手动添加。', 'empty'));
    return;
  }
  const sourceNames = (state.sources_catalog || []).map(s => s.name);
  for (const entry of filtered) {
    const row = node('div', undefined, 'list-row');
    const head = node('div', undefined, 'list-head');
    const info = node('div');
    info.append(
      node('strong', entry.email + (entry.label ? ` · ${entry.label}` : '')),
      node('small', `订阅 ${(entry.sources || []).length} 个部门 · 已送达 ${entry.sent_count || 0} 封 · 更新于 ${(entry.updated_at || '').replace('T', ' ')}`)
    );
    const chip = node('span', entry.enabled ? '自动推送中' : '已停用/退订', 'chip');
    head.append(info, chip);
    row.append(head);

    const chips = node('div', undefined, 'sub-dept-tags');
    for (const s of entry.sources || []) {
      chips.append(node('span', s, 'dept-tag'));
    }
    row.append(chips);

    const actions = node('div', undefined, 'list-actions');
    const toggleLab = node('label', undefined, 'toggle-label');
    const toggleInput = node('input');
    toggleInput.type = 'checkbox';
    toggleInput.checked = entry.enabled;
    toggleInput.disabled = changing;
    toggleInput.addEventListener('change', async () => {
      changing = true;
      try {
        await api('/api/subscribers/toggle', { email: entry.email, enabled: toggleInput.checked });
        await refresh();
        renderSubscribers();
        toast(toggleInput.checked ? `已启用 ${entry.email}` : `已停用 ${entry.email}`);
      } catch (err) {
        toggleInput.checked = !toggleInput.checked;
        toast(err.message, true);
      } finally {
        changing = false;
      }
    });
    toggleLab.append(toggleInput, node('span', '接收邮件自动推送'));

    const remove = node('button', '移除订阅', 'remove');
    remove.disabled = changing;
    remove.addEventListener('click', async () => {
      changing = true;
      try {
        await api('/api/subscribers/delete', { email: entry.email });
        await refresh();
        renderSubscribers();
        toast(`已移除 ${entry.email}`);
      } catch (err) {
        toast(err.message, true);
      } finally {
        changing = false;
      }
    });
    actions.append(toggleLab, remove);
    row.append(actions);

    const details = node('details');
    details.append(node('summary', '修改订阅部门'));
    const multi = node('select');
    multi.multiple = true;
    multi.size = 6;
    const allNames = [...new Set([...sourceNames, ...(entry.sources || [])])];
    fillOptions(multi, Object.fromEntries(allNames.map(n => [n, n])), entry.sources || []);
    const help = node('p', '按住 Ctrl/Shift 可多选部门；保存后立即生效。', 'muted');
    const saveBtn = node('button', '保存部门修改', 'secondary');
    saveBtn.type = 'button';
    saveBtn.addEventListener('click', async () => {
      const picked = [...multi.selectedOptions].map(o => o.value);
      saveBtn.disabled = true;
      try {
        await api('/api/subscribers/save', { email: entry.email, label: entry.label, sources: picked, enabled: entry.enabled });
        await refresh();
        renderSubscribers();
        toast(`已更新 ${entry.email} 的订阅部门`);
      } catch (err) {
        toast(err.message, true);
      } finally {
        saveBtn.disabled = false;
      }
    });
    details.append(multi, help, saveBtn);
    row.append(details);
    box.append(row);
  }
}

function fillSettingsForms() {
  if (!inbox.initialized) {
    inbox.initialized = true;
    view('notices');
  }
  renderPushPreferences();
  el('crawl-interval').value = state.crawl_minutes;
  el('crawl-schedule-current').textContent = ` 当前每 ${state.crawl_minutes} 分钟一轮`;
  const smtp = state.config.smtp || {};
  el('smtp-enabled').checked = smtp.enabled !== false;
  el('smtp-host').value = smtp.host || '';
  el('smtp-port').value = smtp.port || 465;
  el('smtp-security').value = smtp.security || 'ssl';
  el('smtp-username').value = smtp.username || '';
  el('smtp-sender-email').value = smtp.sender_email || '';
  el('smtp-sender-name').value = smtp.sender_name || '东方知讯校园通知助手';
  el('smtp-public-url').value = smtp.public_base_url || '';
  el('smtp-password-hint').textContent = smtp.password_configured
    ? '已保存 SMTP 授权码/密码；如无需修改请留空。'
    : '尚未保存授权码，请填写邮箱 POP3/SMTP 授权码。';
  el('model').value = state.config.model || 'deepseek-flash';
}

async function refresh() {
  const initial = state === null;
  if (initial) el('shell').setAttribute('aria-busy', 'true');
  try {
    state = await api('/api/state');
    render();
  } finally {
    if (initial) el('shell').removeAttribute('aria-busy');
  }
}

async function enter(token) {
  await api('/api/login', { token });
  el('admin-token').value = '';
  el('login').hidden = true;
  el('shell').hidden = false;
  await refresh();
  renderAddSourcePicker();
  renderSubscribers();
  fillSettingsForms();
}

el('login-form').addEventListener('submit', async e => {
  e.preventDefault();
  try {
    await enter(el('admin-token').value);
  } catch (err) {
    el('login-error').textContent = err.message;
  }
});

document.querySelectorAll('[data-view]').forEach(b => b.addEventListener('click', () => {
  if (b.classList.contains('nav')) {
    const collapsed = document.body.classList.contains('sidebar-collapsed');
    if (b.classList.contains('active')) setSidebarCollapsed(!collapsed);
  }
  view(b.dataset.view);
}));

el('sub-pick-all').addEventListener('click', () => {
  for (const s of state?.sources_catalog || []) addSubscriberSources.add(s.name);
  renderAddSourcePicker();
});
el('sub-pick-clear').addEventListener('click', () => {
  addSubscriberSources.clear();
  renderAddSourcePicker();
});
el('sub-filter').addEventListener('input', renderSubscribers);
el('refresh-access').addEventListener('click', async () => {
  try {
    await refresh();
    renderSubscribers();
    toast('订阅列表已刷新');
  } catch (e) {
    toast(e.message, true);
  }
});

el('copy-subscribe-url').addEventListener('click', async () => {
  const link = (state?.config?.smtp?.public_base_url || location.origin).replace(/\/$/, '') + '/subscribe';
  try {
    await navigator.clipboard.writeText(link);
    toast('已复制学生订阅链接：' + link);
  } catch {
    toast('学生订阅页地址：' + link);
  }
});

el('subscriber-form').addEventListener('submit', async e => {
  e.preventDefault();
  const btn = e.target.querySelector('button[type=submit]');
  btn.disabled = true;
  try {
    await api('/api/subscribers/save', {
      email: el('sub-email').value.trim(),
      label: el('sub-label').value.trim(),
      sources: [...addSubscriberSources],
      enabled: true,
    });
    el('sub-email').value = '';
    el('sub-label').value = '';
    await refresh();
    renderSubscribers();
    toast('订阅邮箱已保存并建立当前通知基线');
  } catch (err) {
    toast(err.message, true);
  } finally {
    btn.disabled = false;
  }
});

function currentSmtpFromForm() {
  return {
    enabled: el('smtp-enabled').checked,
    host: el('smtp-host').value.trim(),
    port: Number(el('smtp-port').value),
    security: el('smtp-security').value,
    username: el('smtp-username').value.trim(),
    password: el('smtp-password').value,
    sender_email: el('smtp-sender-email').value.trim() || el('smtp-username').value.trim(),
    sender_name: el('smtp-sender-name').value.trim(),
    public_base_url: el('smtp-public-url').value.trim(),
  };
}

document.querySelectorAll('.preset-btn').forEach(btn => btn.addEventListener('click', () => {
  el('smtp-host').value = btn.dataset.host;
  el('smtp-port').value = btn.dataset.port;
  el('smtp-security').value = btn.dataset.sec;
  toast('已填入邮箱预设，请填写账号与授权码后保存');
}));

el('smtp-form').addEventListener('submit', async e => {
  e.preventDefault();
  if (changing) return;
  changing = true;
  const button = e.target.querySelector('button[type=submit]');
  button.disabled = true;
  try {
    await api('/api/config', { smtp: currentSmtpFromForm() });
    el('smtp-password').value = '';
    await refresh();
    fillSettingsForms();
    toast('SMTP 发信设置已保存');
  } catch (err) {
    toast(err.message, true);
  } finally {
    changing = false;
    button.disabled = false;
  }
});

el('model-form').addEventListener('submit', async e => {
  e.preventDefault();
  if (changing) return;
  changing = true;
  const button = e.target.querySelector('button[type=submit]');
  button.disabled = true;
  try {
    await api('/api/config', {
      model: el('model').value,
      deepseek_key: el('deepseek-key').value.trim(),
    });
    el('deepseek-key').value = '';
    await refresh();
    toast('模型设置已保存');
  } catch (err) {
    toast(err.message, true);
  } finally {
    changing = false;
    button.disabled = false;
  }
});

el('send-test-email').addEventListener('click', async () => {
  const to = el('test-email-to').value.trim();
  if (!to) { toast('请先填写测试收件邮箱地址', true); return; }
  const btn = el('send-test-email');
  btn.disabled = true;
  try {
    const res = await api('/api/smtp/test', { to, smtp: currentSmtpFromForm() });
    toast(res.message);
  } catch (err) {
    toast(err.message, true);
  } finally {
    btn.disabled = false;
  }
});

document.querySelectorAll('.probe').forEach(b => b.addEventListener('click', async () => {
  b.disabled = true;
  try {
    const r = await api('/api/probe', {});
    await refresh();
    toast(r.message, !r.connected);
  } catch (e) {
    toast(e.message, true);
  } finally {
    b.disabled = false;
  }
}));

async function runSearch(offset = 0) {
  if (searchBusy) return;
  if (offset === 0) {
    try {
      searchQuery = {
        q: el('search-input').value,
        source: el('search-source').value,
        start: readChineseDate('search-start'),
        end: readChineseDate('search-end'),
      };
    } catch (error) {
      toast(error.message, true);
      return;
    }
  }
  searchBusy = true;
  el('search-form').querySelector('button').disabled = true;
  el('search-results').setAttribute('aria-busy', 'true');
  const box = el('search-results');
  box.className = 'inbox-list';
  box.textContent = '正在读取通知…';
  try {
    const result = await api('/api/inbox?' + new URLSearchParams({ ...searchQuery, folder: inbox.folder, category: inbox.category, offset }));
    inbox.items = result.items;
    inbox.loaded = true;
    searchOffset = offset;
    renderInboxList();
    for (const name of ['all', 'unread', 'starred']) el('folder-' + name + '-count').textContent = result.counts[name].toLocaleString();
    el('inbox-result-count').textContent = result.total.toLocaleString() + ' 条';
    renderInboxCategories(result.categories);
    el('search-prev').disabled = offset === 0;
    el('search-next').disabled = !result.has_more;
    el('search-page').textContent = `${offset / 20 + 1} / ${Math.max(1, Math.ceil(result.total / 20))}`;
  } catch (error) {
    box.replaceChildren(node('p', error.message, 'empty'));
    el('search-prev').disabled = true;
    el('search-next').disabled = true;
  } finally {
    searchBusy = false;
    el('search-results').removeAttribute('aria-busy');
    el('search-form').querySelector('button').disabled = false;
  }
}

function renderInboxList() {
  const box = el('search-results');
  box.replaceChildren();
  if (!inbox.items.length) {
    box.append(node('div', '这里暂时没有通知，试试其他筛选条件。', 'empty'));
    return;
  }
  for (const item of inbox.items) {
    const row = node('article', undefined, 'inbox-item');
    row.classList.toggle('unread', !item.read);
    row.classList.toggle('selected', inbox.selected?.url === item.url);
    const check = node('input');
    check.type = 'checkbox';
    check.value = item.url;
    check.checked = manualSelection.has(item.url);
    check.setAttribute('aria-label', '选择通知：' + item.title);
    check.addEventListener('change', () => {
      if (check.checked) manualSelection.add(item.url);
      else manualSelection.delete(item.url);
      invalidateManual();
    });
    const open = node('button', undefined, 'notice-open');
    open.type = 'button';
    open.append(node('span', item.source_name || '公开通知', 'notice-source'), node('strong', item.title), node('span', item.digest || '点击阅读通知正文', 'notice-excerpt'));
    open.setAttribute('aria-label', '阅读通知：' + item.title);
    open.addEventListener('click', () => openNotice(item.url));
    const date = node('time', (item.pub_date || item.first_seen || '').slice(0, 10), 'notice-date');
    const star = node('button', item.starred ? '★' : '☆', 'notice-star');
    star.type = 'button';
    star.setAttribute('aria-label', (item.starred ? '取消收藏：' : '收藏通知：') + item.title);
    star.setAttribute('aria-pressed', String(item.starred));
    star.addEventListener('click', async () => {
      star.disabled = true;
      try { await setInboxFlag(item.url, { starred: !item.starred }); }
      catch (error) { toast(error.message, true); }
      finally { star.disabled = false; }
    });
    const category = node('span', item.category_name || '其他信息', 'notice-category');
    category.dataset.category = item.category || 'other';
    row.append(check, open, date, star, category);
    box.append(row);
  }
}

function renderInboxCategories(categories) {
  const box = el('inbox-categories');
  box.replaceChildren();
  fillOptions(el('inbox-category-mobile'), { '': '全部主题', ...Object.fromEntries(categories.map(item => [item.id, item.name])) }, [inbox.category]);
  const all = node('button', '全部主题', 'category-filter');
  all.type = 'button';
  all.classList.toggle('active', !inbox.category);
  all.addEventListener('click', () => setInboxCategory(''));
  box.append(all);
  for (const category of categories) {
    const button = node('button', undefined, 'category-filter');
    button.type = 'button';
    button.dataset.category = category.id;
    button.classList.toggle('active', inbox.category === category.id);
    button.append(node('span', category.name), node('b', String(category.count)));
    button.addEventListener('click', () => setInboxCategory(category.id));
    box.append(button);
  }
}

function setInboxCategory(category) {
  if (searchBusy) return;
  inbox.category = category;
  updateInboxCaption();
  runSearch();
}

function updateInboxCaption() {
  el('inbox-folder-mobile').value = inbox.folder;
  const label = { all: '全部通知', unread: '未读通知', starred: '我的收藏' }[inbox.folder];
  el('inbox-folder-title').textContent = label;
  for (const button of document.querySelectorAll('[data-folder]')) {
    const active = button.dataset.folder === inbox.folder;
    button.classList.toggle('active', active);
    button.setAttribute('aria-pressed', String(active));
  }
}

async function openNotice(url) {
  const sequence = ++inbox.detailSequence;
  inbox.selected = null;
  for (const id of ['reader-star', 'reader-unread', 'reader-pick']) el(id).hidden = true;
  document.body.classList.add('reader-open');
  el('reader-content').replaceChildren(node('div', '正在加载正文…', 'reader-loading'));
  try {
    const item = await api('/api/inbox/detail?' + new URLSearchParams({ url }));
    if (sequence !== inbox.detailSequence) return;
    inbox.selected = item;
    renderReader();
    renderInboxList();
    if (!item.read) await setInboxFlag(url, { read: true });
  } catch (error) {
    if (sequence === inbox.detailSequence) el('reader-content').replaceChildren(node('div', error.message, 'reader-loading'));
  }
}

function renderReader() {
  const item = inbox.selected;
  if (!item) return;
  const box = el('reader-content');
  box.replaceChildren();
  const meta = node('div', undefined, 'reader-meta');
  meta.append(node('span', item.category_name || '公开通知', 'reader-category'), node('time', item.pub_date || '日期未标明'));
  box.append(meta, node('h2', item.title, 'reader-title'));
  const source = node('div', undefined, 'reader-source');
  source.append(node('span', item.source_name || '学校公开网站'));
  const link = node('a', '查看学校原文 ↗');
  link.href = safeLink(item.url);
  link.target = '_blank';
  link.rel = 'noopener noreferrer';
  source.append(link);
  box.append(source);
  if (item.deadline) box.append(node('p', '截止日期：' + item.deadline, 'reader-deadline'));
  box.append(node('div', item.body || item.digest || '本地库暂未收录正文，请打开学校原文查看。', 'reader-body'));
  if (item.files) {
    const files = node('section', undefined, 'reader-attachments');
    files.append(node('h3', '附件信息'), node('p', item.files), node('small', '附件内容请在学校原文中查看，部分附件需要本人登录或验证码。'));
    box.append(files);
  }
  box.append(node('p', '内容来自学校公开通知。以原文最新说明为准。', 'reader-footnote'));
  for (const id of ['reader-star', 'reader-unread', 'reader-pick']) el(id).hidden = false;
  el('reader-star').textContent = item.starred ? '已收藏' : '收藏';
  el('reader-star').setAttribute('aria-pressed', String(item.starred));
  el('reader-unread').textContent = item.read ? '标为未读' : '标为已读';
  el('reader-position').textContent = '通知正文';
  el('reader-pick').textContent = manualSelection.has(item.url) ? '已加入推送清单' : '加入邮件推送清单';
}

async function setInboxFlag(url, change) {
  const result = await api('/api/inbox/flags', { url, ...change });
  const item = inbox.items.find(item => item.url === url);
  const was = item ? { read: item.read, starred: item.starred } : inbox.selected?.url === url ? { read: inbox.selected.read, starred: inbox.selected.starred } : null;
  if (item) Object.assign(item, result);
  if (inbox.selected?.url === url) { Object.assign(inbox.selected, result); renderReader(); }
  if (was) {
    for (const [field, folder, inverse] of [['read', 'unread', true], ['starred', 'starred', false]]) {
      if (was[field] !== result[field]) {
        const element = el('folder-' + folder + '-count');
        const value = Number(element.textContent.replaceAll(',', ''));
        if (Number.isFinite(value)) element.textContent = Math.max(0, value + (result[field] ? (inverse ? -1 : 1) : (inverse ? 1 : -1))).toLocaleString();
      }
    }
  }
  if ((inbox.folder === 'starred' && !result.starred) || (inbox.folder === 'unread' && result.read)) {
    inbox.items = inbox.items.filter(item => item.url !== url);
  }
  renderInboxList();
}

el('search-form').addEventListener('submit', e => { e.preventDefault(); runSearch(); });
el('search-prev').addEventListener('click', () => runSearch(Math.max(0, searchOffset - 20)));
el('search-next').addEventListener('click', () => runSearch(searchOffset + 20));
el('search-reset').addEventListener('click', () => {
  for (const id of ['search-input', 'search-source', 'search-start', 'search-end']) el(id).value = '';
  inbox.category = '';
  runSearch();
});

async function loadSearchFilters() {
  if (filtersLoaded) return;
  try {
    const r = await api('/api/search/filters');
    for (const source of r.sources) {
      const o = node('option', source);
      o.value = source;
      el('search-source').append(o);
    }
    filtersLoaded = true;
  } catch (e) {
    toast(e.message, true);
  }
}

el('logout').addEventListener('click', async () => { await api('/api/logout', {}); showLogin(); });
el('reload-workbench').addEventListener('click', () => { el('radar-frame').src = '/workbench/'; });
setInterval(() => { el('clock').textContent = new Date().toLocaleDateString('zh-CN', { month: 'long', day: 'numeric' }); }, 1000);
setInterval(async () => { if (!el('shell').hidden && !changing) { try { await refresh(); } catch {} } }, 15000);

(async () => {
  const fragment = new URLSearchParams(location.hash.slice(1));
  const token = fragment.get('token');
  history.replaceState(null, '', location.pathname);
  try {
    if (token) await enter(token);
    else {
      await refresh();
      el('login').hidden = true;
      el('shell').hidden = false;
      renderAddSourcePicker();
      renderSubscribers();
      fillSettingsForms();
    }
  } catch (e) {
    showLogin();
    if (token) el('login-error').textContent = e.message;
  }
})();

el('services-start').addEventListener('click', async () => {
  el('services-start').disabled = true;
  try {
    const r = await api('/api/services/start', {});
    await refresh();
    toast(r.message);
  } catch (e) {
    toast(e.message, true);
  } finally {
    el('services-start').disabled = !!state?.services?.starting;
  }
});
setInterval(async () => { if (state?.services?.starting && !el('shell').hidden) { try { await refresh(); } catch {} } }, 3000);

function invalidateManual() {
  updateInboxSelection();
  manualBatch = null;
  el('manual-cancel').hidden = true;
  el('manual-send').hidden = true;
  el('manual-items').replaceChildren();
  el('manual-summary').textContent = '选择已更新，请重新预览后发送。';
  updateComposeSteps();
}

function renderManualTargets() {
  const activeSubs = (state.subscribers || []).filter(s => s.enabled);
  const sig = JSON.stringify(activeSubs.map(s => [s.email, s.label]));
  if (sig === manualTargetSignature) return;
  manualTargetSignature = sig;
  const box = el('manual-targets');
  box.replaceChildren();
  invalidateManual();
  if (!activeSubs.length) {
    box.append(node('p', '暂无已启用订阅邮箱，请先在「订阅邮箱管理」添加或让学生在 /subscribe 订阅。', 'muted'));
    return;
  }
  for (const s of activeSubs) {
    const label = node('label');
    const pick = node('input');
    pick.type = 'checkbox';
    pick.dataset.kind = 'email';
    pick.value = s.email;
    pick.addEventListener('change', invalidateManual);
    label.append(pick, document.createTextNode(' ' + s.email + (s.label ? ' · ' + s.label : '')));
    box.append(label);
  }
}

el('manual-targets-all').addEventListener('click', () => {
  el('manual-targets').querySelectorAll('input[type=checkbox]').forEach(x => { x.checked = true; });
  invalidateManual();
});
el('manual-targets-clear').addEventListener('click', () => {
  el('manual-targets').querySelectorAll('input[type=checkbox]').forEach(x => { x.checked = false; });
  invalidateManual();
});

const manualLabels = {
  wait_resend: '已发过，等待确认是否重发',
  prepared: '待确认',
  queued: '等待发送',
  sending: '发送中',
  sent: '发送成功',
  failed: '发送失败',
  uncertain: '结果不确定，不重发',
  skipped: '已发送、待发或状态变更，已跳过',
  cancelled: '任务已取消，请重新预览',
};

function renderManualBatch(result) {
  manualBatch = result;
  updateComposeSteps();
  el('manual-details').querySelector('summary').textContent = `展开 / 收起发送明细（${result.items.length} 条）`;
  const box = el('manual-items');
  box.replaceChildren();
  for (const item of result.items) {
    const row = node('article', undefined, 'search-result');
    row.append(node('strong', item.target_id + ' · ' + (manualLabels[item.status] || item.status)), node('p', item.message));
    box.append(row);
  }
  const duplicates = result.items.filter(x => x.status === 'wait_resend').length;
  const ready = result.items.filter(x => ['prepared', 'wait_resend'].includes(x.status)).length;
  el('manual-send').textContent = duplicates ? '确认重新发送邮件' : '确认发送邮件';
  el('manual-cancel').hidden = !ready;
  updateInboxSelection();
  el('manual-send').hidden = !ready;
  el('manual-send').disabled = false;
  el('manual-summary').textContent = result.active
    ? '正在发送邮件，请勿关闭服务。结果不确定的邮件不会自动重发。'
    : duplicates
    ? `部分通知已向所选邮箱发送过（${duplicates} 条重复），本次共 ${ready} 封；请核对明细后确认重新发送或取消。`
    : ready
    ? `将发送 ${ready} 封邮件，请核对接收邮箱和通知后确认。`
    : `发送结果：成功 ${result.items.filter(x => x.status === 'sent').length}，失败 ${result.items.filter(x => x.status === 'failed').length}，不确定 ${result.items.filter(x => x.status === 'uncertain').length}，跳过 ${result.items.filter(x => x.status === 'skipped').length}。`;
}

el('manual-clear').addEventListener('click', () => {
  manualSelection.clear();
  el('search-results').querySelectorAll('input[type=checkbox]').forEach(x => { x.checked = false; });
  el('manual-count').textContent = '已选 0 条通知';
  invalidateManual();
});

el('manual-preview').addEventListener('click', async () => {
  const b = el('manual-preview');
  b.disabled = true;
  try {
    const targets = [...el('manual-targets').querySelectorAll('input:checked')].map(x => ({ kind: 'email', id: x.value }));
    renderManualBatch(await api('/api/manual/preview', { urls: [...manualSelection], targets }));
  } catch (e) {
    toast(e.message, true);
  } finally {
    b.disabled = false;
  }
});

el('manual-send').addEventListener('click', async () => {
  if (!manualBatch) return;
  el('manual-send').disabled = true;
  try {
    renderManualBatch(await api('/api/manual/send', {
      batch: manualBatch.batch,
      confirm_resend: manualBatch.items.some(x => x.status === 'wait_resend'),
    }));
  } catch (e) {
    toast(e.message, true);
    el('manual-send').disabled = false;
  }
});

setInterval(async () => {
  if (manualBatch?.active && !el('shell').hidden) {
    const batch = manualBatch.batch;
    try {
      const result = await api('/api/manual/status?batch=' + encodeURIComponent(batch));
      if (manualBatch?.batch === batch) renderManualBatch(result);
    } catch (e) {
      toast(e.message, true);
    }
  }
}, 2000);

el('manual-toggle').addEventListener('click', () => {
  const closed = !el('manual-body').hidden;
  el('manual-body').hidden = closed;
  el('manual-toggle').textContent = closed ? '展开设置' : '收起设置';
  el('manual-toggle').setAttribute('aria-expanded', String(!closed));
});
el('manual-panel').append(el('manual-panel').querySelector('.manual-actions'));
el('manual-details').open = false;

el('search-toggle').addEventListener('click', () => {
  const open = !el('inbox-advanced').open;
  el('inbox-advanced').open = open;
  el('search-toggle').textContent = open ? '收起筛选' : '展开筛选';
  el('search-toggle').setAttribute('aria-expanded', String(open));
});

function selectSearchPage(invert = false, clear = false) {
  const picks = [...el('search-results').querySelectorAll('input[type=checkbox]')];
  if (!picks.length) { toast('请先查询通知'); return; }
  for (const pick of picks) {
    pick.checked = clear ? false : invert ? !pick.checked : true;
    if (pick.checked) manualSelection.add(pick.value);
    else manualSelection.delete(pick.value);
  }
  el('manual-count').textContent = `已选 ${manualSelection.size} 条通知`;
  invalidateManual();
  if (manualSelection.size > 50) toast(`已选 ${manualSelection.size} 条，每批最多推送50条，请取消部分勾选后预览。`);
}
el('search-select-all').addEventListener('click', () => selectSearchPage());
el('search-invert').addEventListener('click', () => selectSearchPage(true));
el('search-deselect-all').addEventListener('click', () => selectSearchPage(false, true));

function setWorkbenchFocus(on) {
  document.body.classList.toggle('workbench-focus', on);
  el('workbench-focus').textContent = on ? '退出专注' : '专注阅读';
  el('workbench-focus').setAttribute('aria-pressed', String(on));
}
el('workbench-focus').addEventListener('click', () => setWorkbenchFocus(!document.body.classList.contains('workbench-focus')));
document.addEventListener('keydown', e => { if (e.key === 'Escape') setWorkbenchFocus(false); });

function readChineseDate(id) {
  const text = el(id).value.trim();
  if (!text) return '';
  const match = text.match(/^(\d{4})[年/.-]\s*(\d{1,2})[月/.-]\s*(\d{1,2})日?$/);
  if (!match) throw new Error('请填写日期，例如2026年10月15日，或点击日历选择');
  const y = Number(match[1]), m = Number(match[2]), d = Number(match[3]), date = new Date(y, m - 1, d);
  if (y < 1000 || date.getFullYear() !== y || date.getMonth() !== m - 1 || date.getDate() !== d) throw new Error('日期无效，请重新选择');
  return `${match[1]}-${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
}
for (const id of ['search-start', 'search-end']) {
  const field = el(id), picker = el(id + '-picker');
  picker.addEventListener('change', () => {
    if (picker.value) { const [y, m, d] = picker.value.split('-'); field.value = `${y}年${m}月${d}日`; }
    else field.value = '';
  });
  field.addEventListener('blur', () => {
    try {
      const iso = readChineseDate(id);
      picker.value = iso;
      if (iso) { const [y, m, d] = iso.split('-'); field.value = `${y}年${m}月${d}日`; }
    } catch {}
  });
}
el('search-reset').addEventListener('click', () => { el('search-start-picker').value = ''; el('search-end-picker').value = ''; });

function setSidebarCollapsed(collapsed) {
  document.body.classList.toggle('sidebar-collapsed', collapsed);
  document.body.classList.remove('workbench-wide-nav');
  try { localStorage.setItem('campus-sidebar-collapsed', String(collapsed)); } catch {}
}
try { setSidebarCollapsed(localStorage.getItem('campus-sidebar-collapsed') === 'true'); } catch { setSidebarCollapsed(false); }

el('crawl-schedule-form').addEventListener('submit', async e => {
  e.preventDefault();
  const value = Number(el('crawl-interval').value);
  if (!Number.isInteger(value) || value < 10 || value > 180) return toast('请输入 10–180 分钟的整数', true);
  try {
    const result = await api('/api/crawl/schedule', { interval_minutes: value });
    state.crawl_minutes = result.interval_minutes;
    el('crawl-schedule-current').textContent = ` 当前每 ${result.interval_minutes} 分钟一轮`;
    await refresh();
    toast('抓取间隔已保存，按新间隔调度');
  } catch (err) {
    toast(err.message, true);
  }
});

function fillOptions(select, options, selected) {
  select.replaceChildren();
  for (const [value, label] of Object.entries(options || {})) {
    const option = node('option', label);
    option.value = value;
    option.selected = selected.includes(value);
    select.append(option);
  }
}

function renderPushPreferences() {
  const p = state.push_preferences || {};
  el('email-push-paused').checked = !!p.email_push_paused;
  el('push-exclude-keywords').value = (p.exclude_keywords || []).join('\n');
  el('push-max-age').value = p.max_age_days || 30;
  fillOptions(el('push-categories'), state.category_options, p.categories || []);
  fillOptions(el('push-exclude-categories'), state.category_options, p.exclude_categories || []);
}

function renderCrawlStatus(c) {
  if (!c) return;
  el('crawl-state-text').textContent = c.available
    ? `${c.crawling ? '正在抓取' : '等待下轮'} · 最近抓取：${c.last_run || '暂无'} · 下次预计：${c.next_run?.replace('T', ' ') || '等待调度信息'}`
    : '通知工作台未连接，暂时无法读取抓取状态';
  const list = el('crawl-sites');
  list.replaceChildren();
  for (const site of c.sites || []) list.append(node('p', `${site.name}：${site.status === 'ok' ? '成功' : site.status} · ${site.count || 0} 条`));
  for (const name of c.unreachable || []) list.append(node('p', `${name}：未接通 / 无可用公开入口`));
}

el('push-preferences-form').addEventListener('submit', async e => {
  e.preventDefault();
  try {
    const value = {
      exclude_keywords: el('push-exclude-keywords').value.split(/\r?\n/).map(x => x.trim()).filter(Boolean),
      categories: [...el('push-categories').selectedOptions].map(o => o.value),
      exclude_categories: [...el('push-exclude-categories').selectedOptions].map(o => o.value),
      max_age_days: Number(el('push-max-age').value),
      email_push_paused: el('email-push-paused').checked,
    };
    await api('/api/push/preferences', value);
    await refresh();
    toast('邮件推送规则已保存；暂停不影响抓取与收件箱浏览');
  } catch (err) {
    toast(err.message, true);
  }
});

el('manual-cancel').addEventListener('click', async () => {
  if (!manualBatch) return;
  try { renderManualBatch(await api('/api/manual/cancel', { batch: manualBatch.batch })); }
  catch (e) { toast(e.message, true); }
});

function showSettingPane(name, focus = false) {
  const tabs = [...document.querySelectorAll('[data-setting-tab]')];
  if (!tabs.some(button => button.dataset.settingTab === name)) return;
  for (const button of tabs) {
    const active = button.dataset.settingTab === name;
    button.setAttribute('aria-selected', String(active));
    button.tabIndex = active ? 0 : -1;
    if (active && focus) button.focus();
  }
  for (const panel of document.querySelectorAll('.settings-pane')) panel.hidden = panel.id !== 'pane-' + name;
  try { sessionStorage.setItem('campus-setting-pane', name); } catch {}
}

for (const button of document.querySelectorAll('[data-setting-tab]')) {
  button.addEventListener('click', () => showSettingPane(button.dataset.settingTab));
  button.addEventListener('keydown', event => {
    const tabs = [...document.querySelectorAll('[data-setting-tab]')];
    let index = tabs.indexOf(button);
    if (event.key === 'ArrowRight') index = (index + 1) % tabs.length;
    else if (event.key === 'ArrowLeft') index = (index + tabs.length - 1) % tabs.length;
    else if (event.key === 'Home') index = 0;
    else if (event.key === 'End') index = tabs.length - 1;
    else return;
    event.preventDefault();
    showSettingPane(tabs[index].dataset.settingTab, true);
  });
}
try { showSettingPane(sessionStorage.getItem('campus-setting-pane') || 'automation'); } catch {}

function updateComposeSteps() {
  const step = manualBatch ? 2 : manualSelection.size ? 1 : 0;
  document.querySelectorAll('.compose-steps li').forEach((item, index) => {
    item.classList.toggle('current', index === step);
    item.classList.toggle('complete', index < step);
    if (index === step) item.setAttribute('aria-current', 'step');
    else item.removeAttribute('aria-current');
  });
}

function updateInboxSelection() {
  const count = manualSelection.size;
  el('manual-count').textContent = `已选 ${count} 条通知`;
  el('inbox-selection-count').textContent = count ? `已选 ${count} 条，跨页选择保留` : '勾选通知后可批量发送邮件';
  el('compose-count').textContent = String(count);
  if (inbox.selected) renderReader();
}

function openCompose() {
  inbox.returnFocus = document.activeElement;
  el('compose-drawer').hidden = false;
  el('compose-backdrop').hidden = false;
  document.body.classList.add('compose-open');
  el('close-compose').focus();
}

function closeCompose(restore = true) {
  if (!el('compose-drawer')) return;
  const wasOpen = !el('compose-drawer').hidden;
  el('compose-drawer').hidden = true;
  el('compose-backdrop').hidden = true;
  document.body.classList.remove('compose-open');
  if (wasOpen && restore && inbox.returnFocus?.isConnected) inbox.returnFocus.focus();
}

el('open-compose').addEventListener('click', openCompose);
el('close-compose').addEventListener('click', () => closeCompose());
el('compose-backdrop').addEventListener('click', () => closeCompose());
for (const button of document.querySelectorAll('[data-folder]')) {
  button.addEventListener('click', () => {
    if (searchBusy) return;
    inbox.folder = button.dataset.folder;
    updateInboxCaption();
    runSearch();
  });
}
el('reader-star').addEventListener('click', async () => {
  if (!inbox.selected) return;
  try { await setInboxFlag(inbox.selected.url, { starred: !inbox.selected.starred }); }
  catch (error) { toast(error.message, true); }
});
el('reader-unread').addEventListener('click', async () => {
  if (!inbox.selected) return;
  try { await setInboxFlag(inbox.selected.url, { read: !inbox.selected.read }); }
  catch (error) { toast(error.message, true); }
});
el('reader-pick').addEventListener('click', () => {
  if (!inbox.selected) return;
  manualSelection.add(inbox.selected.url);
  invalidateManual();
  renderInboxList();
});
el('reader-back').addEventListener('click', () => document.body.classList.remove('reader-open'));
document.addEventListener('keydown', event => {
  if (event.key === 'Escape') {
    closeCompose();
    document.body.classList.remove('reader-open');
  }
  if (event.key === 'Tab' && !el('compose-drawer').hidden) {
    const focusable = [...el('compose-drawer').querySelectorAll('button,input,select,textarea,summary,a[href]')].filter(node => !node.disabled && node.getClientRects().length);
    const first = focusable[0], last = focusable.at(-1);
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
  }
});
el('inbox-folder-mobile').addEventListener('change', event => { inbox.folder = event.target.value; updateInboxCaption(); runSearch(); });
el('inbox-category-mobile').addEventListener('change', event => setInboxCategory(event.target.value));
