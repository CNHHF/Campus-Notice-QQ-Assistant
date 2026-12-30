'use strict';

const el = id => document.getElementById(id);
let catalog = [];
let selectedSources = new Set();
let verifiedToken = '';
let verifiedEmail = '';
let isSubscribed = false;
let cooldownTimer = null;

function showToast(text, isError = false) {
  const box = el('toast');
  box.textContent = text;
  box.classList.toggle('error', isError);
  box.hidden = false;
  clearTimeout(showToast.timer);
  showToast.timer = setTimeout(() => { box.hidden = true; }, 6500);
}

async function api(path, data) {
  const resp = await fetch(path, {
    method: data === undefined ? 'GET' : 'POST',
    headers: data === undefined ? {} : { 'Content-Type': 'application/json' },
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  const payload = await resp.json();
  if (!resp.ok) throw new Error(payload.error || '请求失败');
  return payload;
}

function updateCounts() {
  const count = selectedSources.size;
  el('selected-count').textContent = `已选 ${count} 个部门`;
  if (verifiedToken) {
    el('submit-hint').textContent = count
      ? `已验证 ${verifiedEmail}，将保存 ${count} 个订阅部门。`
      : '请至少勾选 1 个学院或部门后再保存。';
  } else {
    el('submit-hint').textContent = '完成邮箱验证并至少勾选 1 个部门后即可保存。';
  }
}

function renderCatalog() {
  const box = el('dept-groups');
  const keyword = el('dept-filter').value.trim().toLowerCase();
  const filtered = catalog.filter(item => !keyword || item.name.toLowerCase().includes(keyword));
  box.replaceChildren();
  if (!filtered.length) {
    const p = document.createElement('p');
    p.className = 'empty-msg';
    p.textContent = '没有匹配的学院或部门，请更换筛选关键词。';
    box.append(p);
    return;
  }
  const order = ['学院', '部门', '其他部门'];
  const groupTitles = { '学院': '二级学院', '部门': '职能部门与直属单位', '其他部门': '其他发布单位' };
  for (const kind of order) {
    const items = filtered.filter(i => (i.kind || '其他部门') === kind);
    if (!items.length) continue;
    const section = document.createElement('div');
    section.className = 'dept-group';
    const heading = document.createElement('h3');
    const titleSpan = document.createElement('span');
    titleSpan.textContent = groupTitles[kind] || kind;
    const numSpan = document.createElement('span');
    numSpan.textContent = `${items.length} 个`;
    heading.append(titleSpan, numSpan);
    const grid = document.createElement('div');
    grid.className = 'dept-grid';
    for (const item of items) {
      const label = document.createElement('label');
      label.className = 'dept-item' + (selectedSources.has(item.name) ? ' checked' : '');
      const check = document.createElement('input');
      check.type = 'checkbox';
      check.value = item.name;
      check.checked = selectedSources.has(item.name);
      check.addEventListener('change', () => {
        if (check.checked) selectedSources.add(item.name);
        else selectedSources.delete(item.name);
        label.classList.toggle('checked', check.checked);
        updateCounts();
      });
      const name = document.createElement('span');
      name.className = 'dept-name';
      name.textContent = item.name;
      const count = document.createElement('span');
      count.className = 'dept-count';
      count.textContent = item.count ? `${item.count} 条` : '待收录';
      label.append(check, name, count);
      grid.append(label);
    }
    section.append(heading, grid);
    box.append(section);
  }
}

function setVerifiedState(result) {
  verifiedToken = result.verified_token;
  verifiedEmail = result.email;
  isSubscribed = !!result.subscribed;
  el('student-email').value = result.email;
  el('student-email').readOnly = true;
  el('student-code').disabled = true;
  el('send-code-btn').disabled = true;
  el('verify-code-btn').hidden = true;
  el('verified-bar').hidden = false;
  el('verified-email-text').textContent = `已验证邮箱：${result.email}`;
  if (result.subscribed) {
    el('verified-state-text').textContent = result.enabled
      ? `已加载当前订阅（${(result.sources || []).length} 个部门），修改后点击底部保存即可更新`
      : '该邮箱此前已退订；重新勾选部门并保存即可恢复订阅';
    if (result.label) el('student-label').value = result.label;
    if (Array.isArray(result.sources) && result.sources.length) {
      selectedSources = new Set(result.sources);
      renderCatalog();
    }
    el('self-unsub-btn').hidden = !result.enabled;
  } else {
    el('verified-state-text').textContent = '新订阅邮箱验证通过，请在下方勾选部门并保存';
    el('self-unsub-btn').hidden = true;
  }
  updateCounts();
}

function resetEmailVerification() {
  verifiedToken = '';
  verifiedEmail = '';
  isSubscribed = false;
  el('student-email').readOnly = false;
  el('student-code').disabled = false;
  el('student-code').value = '';
  el('send-code-btn').disabled = !!cooldownTimer;
  el('verify-code-btn').hidden = false;
  el('verified-bar').hidden = true;
  el('self-unsub-btn').hidden = true;
  el('result-card').hidden = true;
  updateCounts();
}

function startCooldown(seconds) {
  clearInterval(cooldownTimer);
  let left = seconds;
  const btn = el('send-code-btn');
  const tick = () => {
    if (left <= 0 || verifiedToken) {
      clearInterval(cooldownTimer);
      cooldownTimer = null;
      btn.disabled = !!verifiedToken;
      btn.textContent = '重新发送验证码';
      return;
    }
    btn.disabled = true;
    btn.textContent = `${left} 秒后重发`;
    left -= 1;
  };
  tick();
  cooldownTimer = setInterval(tick, 1000);
}

async function verifyNow() {
  const email = el('student-email').value.trim();
  const code = el('student-code').value.trim();
  if (!email) throw new Error('请先输入接收邮箱地址');
  if (!/^[0-9]{6}$/.test(code)) throw new Error('请输入 6 位数字验证码');
  const result = await api('/api/student/verify-code', { email, code });
  setVerifiedState(result);
  return result;
}

el('send-code-btn').addEventListener('click', async () => {
  const email = el('student-email').value.trim();
  if (!email) { showToast('请先输入接收邮箱地址', true); return; }
  el('send-code-btn').disabled = true;
  try {
    const res = await api('/api/student/send-code', { email });
    showToast(res.message || '验证码已发送至邮箱，请注意查收');
    startCooldown(res.cooldown_seconds || 60);
    el('student-code').focus();
  } catch (err) {
    el('send-code-btn').disabled = false;
    showToast(err.message, true);
  }
});

el('verify-code-btn').addEventListener('click', async () => {
  el('verify-code-btn').disabled = true;
  try {
    const res = await verifyNow();
    showToast(res.subscribed ? '邮箱验证成功，已载入原有订阅设置' : '邮箱验证成功，请勾选部门并保存');
  } catch (err) {
    showToast(err.message, true);
  } finally {
    el('verify-code-btn').disabled = false;
  }
});

el('change-email-btn').addEventListener('click', resetEmailVerification);

el('self-unsub-btn').addEventListener('click', async () => {
  if (!verifiedToken) return;
  el('self-unsub-btn').disabled = true;
  try {
    const res = await api('/api/student/unsubscribe', { verified_token: verifiedToken, email: verifiedEmail });
    el('self-unsub-btn').hidden = true;
    el('verified-state-text').textContent = '已退订全部邮件通知';
    el('result-card').hidden = false;
    el('result-title').textContent = '已取消订阅';
    el('result-body').textContent = res.message;
    showToast(res.message);
  } catch (err) {
    showToast(err.message, true);
  } finally {
    el('self-unsub-btn').disabled = false;
  }
});

el('save-subscribe-btn').addEventListener('click', async () => {
  const btn = el('save-subscribe-btn');
  btn.disabled = true;
  try {
    if (!verifiedToken) {
      await verifyNow();
    }
    if (!selectedSources.size) throw new Error('请至少勾选一个要订阅的学院或部门');
    const res = await api('/api/student/subscribe', {
      verified_token: verifiedToken,
      email: verifiedEmail,
      label: el('student-label').value.trim(),
      sources: [...selectedSources],
    });
    el('self-unsub-btn').hidden = false;
    el('verified-state-text').textContent = `当前已订阅 ${res.sources.length} 个部门，新通知将自动发往此邮箱`;
    el('result-card').hidden = false;
    el('result-title').textContent = '订阅保存成功';
    el('result-body').textContent = `${res.email} 已成功订阅：${res.sources.join('、')}。后续有新通知发布时会发送邮件提醒。`;
    showToast(res.message);
  } catch (err) {
    showToast(err.message, true);
  } finally {
    btn.disabled = false;
  }
});

el('dept-filter').addEventListener('input', renderCatalog);
el('pick-all').addEventListener('click', () => {
  for (const item of catalog) selectedSources.add(item.name);
  renderCatalog();
  updateCounts();
});
el('pick-colleges').addEventListener('click', () => {
  for (const item of catalog) if (item.kind === '学院') selectedSources.add(item.name);
  renderCatalog();
  updateCounts();
});
el('pick-offices').addEventListener('click', () => {
  for (const item of catalog) if (item.kind === '部门') selectedSources.add(item.name);
  renderCatalog();
  updateCounts();
});
el('pick-clear').addEventListener('click', () => {
  selectedSources.clear();
  renderCatalog();
  updateCounts();
});

async function init() {
  const params = new URLSearchParams(location.search);
  const unsubToken = params.get('unsubscribe');
  if (unsubToken) {
    el('subscribe-view').hidden = true;
    el('unsubscribe-view').hidden = false;
    try {
      const info = await api('/api/student/unsubscribe-info?token=' + encodeURIComponent(unsubToken));
      el('unsub-desc').textContent = info.enabled
        ? `即将退订邮箱 ${info.email_masked} 的校园通知邮件推送，以下为当前订阅部门：`
        : `邮箱 ${info.email_masked} 当前已处于退订状态。`;
      const chips = el('unsub-depts');
      chips.replaceChildren();
      for (const name of info.sources || []) {
        const s = document.createElement('span');
        s.className = 'unsub-chip';
        s.textContent = name;
        chips.append(s);
      }
      el('confirm-unsub').disabled = !info.enabled;
      el('confirm-unsub').addEventListener('click', async () => {
        el('confirm-unsub').disabled = true;
        try {
          const res = await api('/api/student/unsubscribe', { token: unsubToken });
          el('unsub-desc').textContent = res.message;
          showToast(res.message);
        } catch (err) {
          el('confirm-unsub').disabled = false;
          showToast(err.message, true);
        }
      });
    } catch (err) {
      el('unsub-desc').textContent = err.message;
      el('confirm-unsub').hidden = true;
    }
  }
  try {
    const meta = await api('/api/student/meta');
    catalog = meta.sources || [];
    const pill = el('meta-status');
    pill.textContent = meta.smtp_ready
      ? `邮件服务已就绪 · 已归档 ${(meta.notice_count || 0).toLocaleString()} 条通知 · 每 ${meta.crawl_minutes || 60} 分钟更新`
      : '发信邮箱尚未配置（请联系管理员）';
    pill.classList.toggle('ready', !!meta.smtp_ready);
    el('smtp-warning').hidden = !!meta.smtp_ready || !!unsubToken;
    renderCatalog();
    updateCounts();
  } catch (err) {
    el('meta-status').textContent = err.message;
    showToast(err.message, true);
  }
}

init();
