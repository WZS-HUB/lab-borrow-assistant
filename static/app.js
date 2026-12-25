const $ = (sel, root = document) => root.querySelector(sel);

let ASSETS = [];
let STATE = null;

async function api(path, options = {}) {
  const init = { method: options.method || 'GET', headers: {} };
  if (options.body !== undefined) {
    init.headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(options.body);
  }
  const res = await fetch(path, init);
  let data = null;
  try {
    data = await res.json();
  } catch (e) {
    throw new Error(`服务返回了无法解析的内容（HTTP ${res.status}）`);
  }
  if (!res.ok || data.ok === false) {
    const err = new Error((data.error && data.error.message) || `请求失败（HTTP ${res.status}）`);
    err.code = data.error && data.error.code;
    throw err;
  }
  return data;
}

function tagClass(status) {
  if (!status) return 'muted';
  if (status.startsWith('逾期')) return 'danger';
  if (status === '今日到期' || status === '未约归期') return 'warn';
  if (status === '在柜' || status === '已点收') return 'ok';
  return 'muted';
}

function tag(text) {
  const span = document.createElement('span');
  span.className = `tag ${tagClass(text)}`;
  span.textContent = text || '—';
  return span;
}

function cell(text) {
  const td = document.createElement('td');
  td.textContent = text === null || text === undefined || text === '' ? '—' : text;
  return td;
}

function setStatus(node, message, kind = '') {
  node.textContent = message || '';
  node.className = `status ${kind}`.trim();
}

/* ---------- 页签 ---------- */
document.querySelectorAll('.tab').forEach((button) => {
  button.addEventListener('click', () => {
    document.querySelectorAll('.tab').forEach((item) => item.classList.remove('active'));
    document.querySelectorAll('.panel').forEach((item) => item.classList.remove('active'));
    button.classList.add('active');
    $(`#panel-${button.dataset.tab}`).classList.add('active');
    if (button.dataset.tab === 'out') refreshOut();
    if (button.dataset.tab === 'state') refreshState();
  });
});

/* ---------- 基础数据 ---------- */
async function refreshState() {
  try {
    STATE = await api('/api/state');
  } catch (e) {
    $('#business-now').textContent = '读取失败';
    return;
  }
  $('#business-now').textContent = STATE.business_now;
  const badge = $('#model-badge');
  if (STATE.model_configured) {
    badge.textContent = '课程接口已配置';
    badge.className = 'badge';
  } else {
    badge.textContent = '离线替身（真实调用未验证）';
    badge.className = 'badge offline';
  }

  const kv = $('#state-kv');
  kv.innerHTML = '';
  const rows = [
    ['交接时点', STATE.handover_at],
    ['班次时钟', STATE.business_now],
    ['数据初始化', STATE.seeded_at || '—'],
    ['设备台账核对码', `${STATE.sources.assets_sha || '—'}（${STATE.sources.assets_rows || '?'} 行）`],
    ['借用登记簿核对码', `${STATE.sources.records_sha || '—'}（${STATE.sources.records_rows || '?'} 行）`],
    ['设备件数', `${STATE.stats.assets}`],
    ['登记笔数', `${STATE.stats.records}`],
    ['在外设备', `${STATE.stats.out}`],
    ['逾期（含已到期）', `${STATE.stats.overdue}`],
    ['未约归期', `${STATE.stats.unknown_due}`],
    ['本地库文件', STATE.db_path],
  ];
  rows.forEach(([key, value]) => {
    const dt = document.createElement('dt');
    dt.textContent = key;
    const dd = document.createElement('dd');
    dd.textContent = value;
    kv.append(dt, dd);
  });
  if (!$('#clock-input').value) $('#clock-input').value = STATE.business_now;
}

async function loadAssets() {
  const data = await api('/api/assets');
  ASSETS = data.assets;
  const select = $('#f-asset');
  const current = select.value;
  select.innerHTML = '';
  ASSETS.forEach((asset) => {
    const option = document.createElement('option');
    option.value = asset.asset_id;
    const holder = asset.open ? ` · 在外：${asset.open.borrower}` : '';
    option.textContent = `${asset.asset_id}　${asset.name}　${asset.model} · ${asset.status}${holder}`;
    select.append(option);
  });
  if (current) select.value = current;

  ['#asset-list', '#borrower-list', '#borrower-list-2'].forEach((sel) => {
    const list = $(sel);
    if (!list) return;
    list.innerHTML = '';
  });
  const assetList = $('#asset-list');
  ASSETS.forEach((asset) => {
    const option = document.createElement('option');
    option.value = asset.asset_id;
    option.label = `${asset.name} ${asset.model}`;
    assetList.append(option);
  });
}

async function loadBorrowers() {
  const data = await api('/api/borrowers');
  document.querySelectorAll('#borrower-list, #borrower-list-2').forEach((list) => {
    list.innerHTML = '';
    data.names.forEach((name) => {
      const option = document.createElement('option');
      option.value = name;
      list.append(option);
    });
  });
}

/* ---------- 在借 ---------- */
async function refreshOut() {
  let data;
  try {
    data = await api('/api/out');
  } catch (e) {
    setStatus($('#out-summary'), e.message, 'err');
    return;
  }
  const body = $('#tbl-out tbody');
  body.innerHTML = '';
  data.items.forEach((item) => {
    const tr = document.createElement('tr');
    tr.append(
      cell(item.asset_id),
      cell(`${item.name} ${item.model}`),
      cell(item.borrower),
      cell(item.purpose),
      cell(item.lend_at),
      cell(item.due_date || '未约定'),
    );
    const td = document.createElement('td');
    td.append(tag(item.status));
    tr.append(td);
    body.append(tr);
  });
  if (!data.items.length) {
    const tr = document.createElement('tr');
    const td = document.createElement('td');
    td.colSpan = 7;
    td.textContent = '没有在外设备。';
    tr.append(td);
    body.append(tr);
  }
  const overdue = data.items.filter((item) => (item.overdue_days || 0) > 0).length;
  const unknown = data.items.filter((item) => !item.due_date).length;
  setStatus(
    $('#out-summary'),
    `在借 ${data.items.length} 件，逾期 ${overdue} 件，未约归期 ${unknown} 件。`,
  );
  const summary = await api('/api/summary');
  $('#summary-box').textContent = summary.text;
}

/* ---------- 设备历史 ---------- */
async function queryHistory() {
  const code = $('#history-code').value.trim().toUpperCase();
  if (!code) return;
  const body = $('#tbl-history tbody');
  const leadsBox = $('#history-leads');
  body.innerHTML = '';
  leadsBox.innerHTML = '';
  let data;
  try {
    data = await api(`/api/history/${encodeURIComponent(code)}`);
  } catch (e) {
    $('#history-head').textContent = e.message;
    return;
  }
  const asset = data.data.asset;
  $('#history-head').textContent =
    `${asset.asset_id}　${asset.name}　${asset.model}　平时归位：${asset.home_location}` +
    `　当前：${data.data.status}　历史 ${data.data.records.length} 笔`;
  data.data.records.forEach((item) => {
    const tr = document.createElement('tr');
    tr.append(
      cell(item.book_ref || `软件 #${item.id}`),
      cell(item.borrower),
      cell(item.purpose),
      cell(item.lend_at),
      cell(item.lend_teacher),
      cell(item.due_date || '未约定'),
      cell(item.return_at || '未点收'),
      cell(item.return_teacher),
    );
    const td = document.createElement('td');
    td.append(tag(item.status));
    tr.append(td);
    body.append(tr);
  });
  const info = await api(`/api/leads?q=${encodeURIComponent(code)}`);
  const hits = (info.asset && info.asset.hits) || [];
  if (!hits.length) {
    const li = document.createElement('li');
    li.textContent = '资料里没有直接提到这件设备。';
    leadsBox.append(li);
  }
  hits.forEach((hit) => {
    const li = document.createElement('li');
    const src = document.createElement('span');
    src.className = 'src';
    src.textContent = `${hit.source} 第 ${hit.line} 行`;
    li.append(src, document.createTextNode(hit.text));
    leadsBox.append(li);
  });
}

/* ---------- 借用人 ---------- */
async function queryBorrower() {
  const name = $('#borrower-name').value.trim();
  if (!name) return;
  const body = $('#tbl-borrower tbody');
  body.innerHTML = '';
  let data;
  try {
    data = await api(`/api/borrower/${encodeURIComponent(name)}`);
  } catch (e) {
    return;
  }
  data.items.forEach((item) => {
    const tr = document.createElement('tr');
    tr.append(
      cell(item.asset_id),
      cell(`${item.name} ${item.model}`),
      cell(item.purpose),
      cell(item.lend_at),
      cell(item.due_date || '未约定'),
      cell(item.return_at || '未点收'),
    );
    const td = document.createElement('td');
    td.append(tag(item.status));
    tr.append(td);
    body.append(tr);
  });
  if (!data.items.length) {
    const tr = document.createElement('tr');
    const td = document.createElement('td');
    td.colSpan = 7;
    td.textContent = '这位借用人没有登记记录。';
    tr.append(td);
    body.append(tr);
  }
}

/* ---------- 线索 ---------- */
async function queryLeads() {
  const query = $('#leads-q').value.trim();
  const list = $('#leads-list');
  list.innerHTML = '';
  if (!query) return;
  const data = await api(`/api/leads?q=${encodeURIComponent(query)}`);
  const hits = (data.asset && data.asset.hits) || [];
  if (!hits.length) {
    const li = document.createElement('li');
    li.textContent = '没有匹配的行。';
    list.append(li);
    return;
  }
  hits.forEach((hit) => {
    const li = document.createElement('li');
    const src = document.createElement('span');
    src.className = 'src';
    src.textContent = `${hit.source} 第 ${hit.line} 行`;
    li.append(src, document.createTextNode(hit.text));
    list.append(li);
  });
}

/* ---------- 办理 ---------- */
function renderIssue(container, issue, kind) {
  const div = document.createElement('div');
  div.className = `issue ${kind}`;
  div.textContent = issue.message;
  container.append(div);
}

function clearCheck() {
  $('#check-blocking').innerHTML = '';
  $('#check-warnings').innerHTML = '';
  $('#check-candidates').innerHTML = '';
  $('#draft-notes').innerHTML = '';
}

function renderCheck(check) {
  clearCheck();
  if (!check.blocking.length && !check.warnings.length) {
    const div = document.createElement('div');
    div.className = 'issue ok';
    div.textContent = '核对通过：设备、借用人、日期都能对上，可以办理。';
    $('#check-blocking').append(div);
  }
  check.blocking.forEach((issue) => renderIssue($('#check-blocking'), issue, 'blocking'));
  check.warnings.forEach((issue) => renderIssue($('#check-warnings'), issue, 'warning'));

  if (check.candidates.length) {
    const box = document.createElement('div');
    box.className = 'candidates';
    check.candidates.forEach((item) => {
      const row = document.createElement('div');
      row.className = 'candidate';
      const text = document.createElement('span');
      text.textContent =
        `${item.asset_id}　${item.name}　${item.model}　${item.status}` +
        (item.holder ? `（${item.holder}）` : '');
      const btn = document.createElement('button');
      btn.className = 'ghost mini';
      btn.type = 'button';
      btn.textContent = '选这件';
      btn.addEventListener('click', () => {
        $('#f-asset').value = item.asset_id;
        setStatus($('#draft-status'), `已选 ${item.asset_id}，请再确认借用人、日期后办理。`, 'ok');
        updateSubmitState();
      });
      row.append(text, btn);
      box.append(row);
    });
    $('#check-candidates').append(box);
  }

  const draft = check.draft;
  const notes = document.createElement('div');
  notes.className = 'notes';
  const quote = document.createElement('div');
  quote.className = 'quote';
  quote.textContent = draft.quote || '（无原文）';
  const meta = document.createElement('div');
  meta.textContent = `整理来源：${draft.source}`;
  notes.append(quote, meta);
  $('#draft-notes').append(notes);
}

function fillForm(check) {
  const resolved = check.resolved;
  if (resolved.action === 'lend' || resolved.action === 'return') {
    $('#f-action').value = resolved.action;
  }
  if (resolved.asset_id) $('#f-asset').value = resolved.asset_id;
  if (resolved.borrower) $('#f-borrower').value = resolved.borrower;
  if (resolved.purpose) $('#f-purpose').value = resolved.purpose;
  if (resolved.due_date) $('#f-due').value = resolved.due_date;
  syncActionRows();
  updateSubmitState();
}

function syncActionRows() {
  const isLend = $('#f-action').value === 'lend';
  $('#row-borrower').style.display = isLend ? '' : 'none';
  $('#row-purpose').style.display = isLend ? '' : 'none';
  $('#row-due').style.display = isLend ? '' : 'none';
  $('#btn-submit').textContent = isLend ? '确认借出' : '确认点收';
}

function updateSubmitState() {
  const isLend = $('#f-action').value === 'lend';
  const ok =
    $('#f-asset').value &&
    $('#f-teacher').value.trim() &&
    (!isLend || $('#f-borrower').value.trim());
  $('#btn-submit').disabled = !ok;
}

async function doDraft() {
  const text = $('#draft-text').value.trim();
  const status = $('#draft-status');
  setStatus(status, '正在整理…');
  clearCheck();
  try {
    const data = await api('/api/draft', { method: 'POST', body: { text } });
    renderCheck(data.check);
    fillForm(data.check);
    const blocking = data.check.blocking.length;
    setStatus(
      status,
      blocking
        ? `整理出草稿，但有 ${blocking} 处需要你先核对。`
        : '整理出草稿，核对后即可办理。',
      blocking ? 'err' : 'ok',
    );
  } catch (e) {
    clearCheck();
    setStatus(status, e.message, 'err');
  }
}

async function submitDesk(event) {
  event.preventDefault();
  const status = $('#submit-status');
  const isLend = $('#f-action').value === 'lend';
  const payload = {
    asset_id: $('#f-asset').value,
    teacher: $('#f-teacher').value.trim(),
  };
  if (isLend) {
    payload.borrower = $('#f-borrower').value.trim();
    payload.purpose = $('#f-purpose').value.trim();
    payload.due_date = $('#f-due').value || null;
  }
  $('#btn-submit').disabled = true;
  setStatus(status, '正在办理…');
  try {
    const data = await api(isLend ? '/api/lend' : '/api/receive', {
      method: 'POST',
      body: payload,
    });
    const record = data.record;
    const line = isLend
      ? `已借出 ${record.asset_id} 给 ${record.borrower}，借出签认 ${record.lend_at}。`
      : `已点收 ${record.asset_id}，点收签认 ${record.return_at}，原借用人 ${record.borrower}。`;
    setStatus(status, line, 'ok');
    localStorage.setItem('teacher', payload.teacher);
    $('#summary-box').textContent = data.summary;
    await loadAssets();
    await refreshOut();
    await refreshState();
  } catch (e) {
    setStatus(status, e.message, 'err');
  } finally {
    updateSubmitState();
  }
}

/* ---------- 绑定 ---------- */
$('#btn-draft').addEventListener('click', doDraft);
$('#btn-clear').addEventListener('click', () => {
  $('#draft-text').value = '';
  $('#f-borrower').value = '';
  $('#f-purpose').value = '';
  $('#f-due').value = '';
  clearCheck();
  setStatus($('#draft-status'), '已清空，可以手动填写并办理。');
});
$('#btn-refresh-out').addEventListener('click', refreshOut);
$('#btn-history').addEventListener('click', queryHistory);
$('#btn-borrower').addEventListener('click', queryBorrower);
$('#btn-leads').addEventListener('click', queryLeads);
$('#desk-form').addEventListener('submit', submitDesk);
['#f-action', '#f-asset', '#f-borrower', '#f-teacher'].forEach((sel) => {
  $(sel).addEventListener('change', () => {
    syncActionRows();
    updateSubmitState();
  });
  $(sel).addEventListener('input', updateSubmitState);
});
$('#f-teacher').value = localStorage.getItem('teacher') || '';
$('#btn-clock').addEventListener('click', async () => {
  const status = $('#clock-status');
  try {
    const data = await api('/api/clock', { method: 'POST', body: { now: $('#clock-input').value.trim() } });
    setStatus(status, `班次时钟已设为 ${data.business_now}`, 'ok');
    await refreshState();
    await refreshOut();
  } catch (e) {
    setStatus(status, e.message, 'err');
  }
});

(async function init() {
  syncActionRows();
  await refreshState();
  await loadAssets();
  await loadBorrowers();
  updateSubmitState();
  await refreshOut();
})();
