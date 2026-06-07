const state = {
  projects: [],
  current: null,
  files: [],
  fields: [],
  resources: [],
  risks: [],
  notices: [],
  reports: [],
  settings: null,
  activeTab: 'overview',
  mapView: null,
};

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));
const DEFAULT_DEEPSEEK_BASE_URL = 'https://api.deepseek.com';

async function api(path, options = {}) {
  const headers = options.body instanceof FormData ? {} : { 'Content-Type': 'application/json' };
  const response = await fetch(path, { ...options, headers: { ...headers, ...(options.headers || {}) } });
  const contentType = response.headers.get('Content-Type') || '';
  const data = contentType.includes('application/json') ? await response.json() : await response.text();
  if (!response.ok) {
    throw new Error(data?.error || data || `请求失败：${response.status}`);
  }
  return data;
}

function toast(message) {
  const node = $('#toast');
  node.textContent = message;
  node.classList.remove('hidden');
  clearTimeout(window.__toastTimer);
  window.__toastTimer = setTimeout(() => node.classList.add('hidden'), 2600);
}

function compact(value, fallback = '未填写') {
  return value && String(value).trim() ? value : fallback;
}

function riskClass(level) {
  if (level === '高') return 'level-high';
  if (level === '中') return 'level-mid';
  return 'level-low';
}

function formatSize(size) {
  if (!size) return '0 B';
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / 1024 / 1024).toFixed(1)} MB`;
}

function clamp(value, min, max) {
  return Math.max(min, Math.min(max, value));
}

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, (char) => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;',
  }[char]));
}

function displayText(value, fallback = '未提取') {
  if (value === null || value === undefined || String(value).trim() === '') return fallback;
  if (Array.isArray(value) || typeof value === 'object') return JSON.stringify(value);
  return String(value);
}

function noticeField(label, value) {
  const missing = value === null || value === undefined || String(value).trim() === '';
  return `
    <div class="notice-field ${missing ? 'notice-field-empty' : ''}">
      <span>${escapeHtml(label)}</span>
      <strong>${escapeHtml(displayText(value))}</strong>
    </div>
  `;
}

function noticeSection(title, fields) {
  return `
    <section class="notice-section">
      <h4>${escapeHtml(title)}</h4>
      <div class="notice-field-grid">
        ${fields.map(([label, value]) => noticeField(label, value)).join('')}
      </div>
    </section>
  `;
}

function listFromValue(value) {
  if (!value) return [];
  if (Array.isArray(value)) return value;
  if (typeof value === 'string') {
    try {
      const parsed = JSON.parse(value);
      if (Array.isArray(parsed)) return parsed;
    } catch {
      return value.split(/\n+/).map((item) => item.trim()).filter(Boolean);
    }
  }
  return [];
}

function renderNoticeRisks(value) {
  const items = listFromValue(value);
  if (!items.length) return '<p class="muted">暂无逐条风险</p>';
  return `
    <ul class="notice-risk-list">
      ${items.map((item) => {
        if (typeof item === 'string') return `<li>${escapeHtml(item)}</li>`;
        const meta = [item.risk_type, item.level].filter(Boolean).join(' · ');
        return `
          <li>
            <strong>${escapeHtml(item.title || item.risk_type || '风险事项')}</strong>
            ${meta ? `<span>${escapeHtml(meta)}</span>` : ''}
            <p>${escapeHtml(item.description || item.evidence || '')}</p>
            ${item.suggestion ? `<p>建议：${escapeHtml(item.suggestion)}</p>` : ''}
          </li>
        `;
      }).join('')}
    </ul>
  `;
}

async function loadProjects(selectId = null) {
  const data = await api('/api/projects');
  state.projects = data.items || [];
  renderProjectList();
  if (selectId) {
    const item = state.projects.find((project) => project.id === selectId);
    if (item) await selectProject(item.id);
  } else if (state.current) {
    const exists = state.projects.find((project) => project.id === state.current.id);
    if (exists) state.current = exists;
    renderCurrent();
  }
}

function renderProjectList() {
  const keyword = $('#projectSearch').value.trim().toLowerCase();
  const list = $('#projectList');
  const projects = state.projects.filter((project) => {
    const haystack = [project.name, project.mine_name, project.mineral_type, project.location].join(' ').toLowerCase();
    return !keyword || haystack.includes(keyword);
  });
  list.innerHTML = projects.map((project) => `
    <button class="project-item ${state.current?.id === project.id ? 'active' : ''}" data-project-id="${project.id}">
      <strong>${compact(project.name)}</strong>
      <span>${compact(project.mineral_type)} · ${compact(project.risk_level, '未评估')}风险</span>
      <span>${compact(project.location)}</span>
    </button>
  `).join('') || '<p class="muted">暂无项目</p>';
}

async function selectProject(projectId) {
  state.current = await api(`/api/projects/${projectId}`);
  renderCurrent();
  await Promise.all([loadFiles(), loadFields(), loadResources(), loadRisks(), loadNotices(), loadReports()]);
}

function renderCurrent() {
  renderProjectList();
  if (!state.current?.id) {
    $('#emptyState').classList.remove('hidden');
    $('#projectPanel').classList.add('hidden');
    $('#currentTitle').textContent = '请选择或新建项目';
    $('#statusBadge').textContent = '未加载';
    $('#deleteProjectBtn').disabled = true;
    return;
  }
  $('#emptyState').classList.add('hidden');
  $('#projectPanel').classList.remove('hidden');
  $('#currentTitle').textContent = state.current.name || '未命名项目';
  $('#statusBadge').textContent = compact(state.current.risk_level, '未评估');
  $('#deleteProjectBtn').disabled = !state.current?.id;
  $$('[data-project-field]').forEach((input) => {
    input.value = state.current[input.dataset.projectField] || '';
  });
}

async function createProject(event) {
  event.preventDefault();
  const payload = {
    name: $('#newProjectName').value.trim(),
  };
  if (!payload.name) {
    toast('项目名称不能为空');
    return;
  }
  const project = await api('/api/projects', { method: 'POST', body: JSON.stringify(payload) });
  $('#projectDialog').close();
  $('#projectDialogForm').reset();
  toast('项目已创建');
  await loadProjects(project.id);
}

async function deleteCurrentProject() {
  if (!state.current?.id) return;
  const name = state.current.name || '当前项目';
  if (!confirm(`确定删除“${name}”？该项目的资料、公告分析和报告都会一起删除。`)) return;
  await api(`/api/projects/${state.current.id}`, { method: 'DELETE' });
  state.current = null;
  state.files = [];
  state.fields = [];
  state.resources = [];
  state.risks = [];
  state.notices = [];
  state.reports = [];
  renderCurrent();
  toast('项目已删除');
  await loadProjects();
}

async function saveProject() {
  if (!state.current) return;
  const payload = {};
  $$('[data-project-field]').forEach((input) => {
    payload[input.dataset.projectField] = input.value.trim();
  });
  state.current = await api(`/api/projects/${state.current.id}`, { method: 'PATCH', body: JSON.stringify(payload) });
  toast('项目已保存');
  await loadProjects();
}

async function loadFiles() {
  if (!state.current) return;
  const data = await api(`/api/projects/${state.current.id}/files`);
  state.files = data.items || [];
  renderFiles();
}

function renderFiles() {
  $('#filesTable').innerHTML = state.files.map((file) => `
    <tr>
      <td>${file.file_name}</td>
      <td>${compact(file.document_type)}</td>
      <td>${formatSize(file.file_size)}</td>
      <td>${compact(file.parse_status)}</td>
      <td>${file.page_count || 0}</td>
      <td>
        <button class="ghost-btn compact" data-parse-file="${file.id}">解析</button>
        <button class="danger-btn compact" data-delete-file="${file.id}">删除</button>
      </td>
    </tr>
  `).join('') || '<tr><td colspan="6" class="muted">暂无文件</td></tr>';
}

async function uploadFiles(event) {
  event.preventDefault();
  if (!state.current) return;
  const input = $('#fileInput');
  if (!input.files.length) {
    toast('请选择文件');
    return;
  }
  const form = new FormData();
  Array.from(input.files).forEach((file) => form.append('file', file));
  form.append('document_type', $('#documentType').value);
  await api(`/api/projects/${state.current.id}/files`, { method: 'POST', body: form });
  input.value = '';
  toast('文件已上传');
  await loadFiles();
}

async function parseFile(fileId) {
  const result = await api(`/api/files/${fileId}/parse`, { method: 'POST' });
  toast(result.error ? `解析失败：${result.error}` : `解析完成：${result.pages} 页/块`);
  await loadFiles();
}

async function deleteFile(fileId) {
  await api(`/api/files/${fileId}`, { method: 'DELETE' });
  toast('文件已删除');
  await loadFiles();
}

async function loadFields() {
  if (!state.current) return;
  const data = await api(`/api/projects/${state.current.id}/fields`);
  state.fields = data.items || [];
  renderFields();
}

function renderFields() {
  $('#fieldsTable').innerHTML = state.fields.map((field) => `
    <tr>
      <td>${field.module}</td>
      <td>${field.field_label}</td>
      <td><textarea rows="2" data-field-value="${field.id}">${field.final_value || ''}</textarea></td>
      <td>${Math.round((field.confidence || 0) * 100)}%</td>
      <td><button class="ghost-btn compact" data-save-field="${field.id}">保存</button></td>
    </tr>
  `).join('') || '<tr><td colspan="5" class="muted">暂无分析字段</td></tr>';
}

async function saveField(fieldId) {
  const value = $(`[data-field-value="${fieldId}"]`).value;
  await api(`/api/fields/${fieldId}`, { method: 'PATCH', body: JSON.stringify({ final_value: value }) });
  toast('字段已保存');
  await loadFields();
}

async function loadResources() {
  if (!state.current) return;
  const data = await api(`/api/projects/${state.current.id}/resources`);
  state.resources = data.items || [];
  renderResources();
}

function renderResources() {
  $('#resourcesTable').innerHTML = state.resources.map((item) => `
    <tr>
      <td>${compact(item.mineral_name)}</td>
      <td>${compact(item.resource_category)}</td>
      <td>${compact(item.resource_code)}</td>
      <td>${compact(item.ore_amount)}</td>
      <td>${compact(item.data_scope)}</td>
    </tr>
  `).join('') || '<tr><td colspan="5" class="muted">暂无资源量数据</td></tr>';
}

async function loadRisks() {
  if (!state.current) return;
  const data = await api(`/api/projects/${state.current.id}/risks`);
  state.risks = data.items || [];
  renderRisks();
}

function renderRisks() {
  $('#risksList').innerHTML = state.risks.map((risk) => `
    <article class="risk-item">
      <header>
        <div>
          <strong>${risk.title}</strong>
          <p>${compact(risk.description)}</p>
        </div>
        <span class="level ${riskClass(risk.level)}">${risk.level}</span>
      </header>
      <p>${compact(risk.suggestion)}</p>
      <button class="ghost-btn compact" data-ignore-risk="${risk.id}">忽略</button>
    </article>
  `).join('') || '<p class="muted">暂无风险</p>';
}

async function ignoreRisk(riskId) {
  await api(`/api/risks/${riskId}`, { method: 'PATCH', body: JSON.stringify({ status: 'ignored' }) });
  toast('风险已忽略');
  await loadRisks();
}

async function runAnalysis() {
  if (!state.current) return;
  toast('正在调用 DeepSeek 分析，请稍候');
  const result = await api(`/api/projects/${state.current.id}/analysis/geology`, { method: 'POST' });
  toast(`DeepSeek 分析完成：字段 ${result.fields}，资源量 ${result.resources}，风险 ${result.risks}`);
  await selectProject(state.current.id);
}

async function loadNotices() {
  if (!state.current) return;
  const data = await api(`/api/projects/${state.current.id}/auction-notices`);
  state.notices = data.items || [];
  state.mapView = null;
  renderNotices();
  renderMapSummary();
}

function renderNotices() {
  $('#noticeList').innerHTML = state.notices.map((notice) => `
    <article class="notice-item">
      <header>
        <div>
          <strong>${escapeHtml(compact(notice.title))}</strong>
          <p>${escapeHtml(compact(notice.notice_type))} · ${escapeHtml(compact(notice.publish_date))} · ${escapeHtml(compact(notice.source_site))}</p>
        </div>
        <span class="status-badge">${escapeHtml(compact(notice.is_clean_transfer))}</span>
      </header>
      <div class="notice-summary-line">
        <span>矿山：${escapeHtml(compact(notice.mine_name || notice.mining_right_name))}</span>
        <span>矿种：${escapeHtml(compact(notice.mineral_type))}</span>
        <span>起始价：${escapeHtml(compact(notice.starting_price))}</span>
        <span>保证金：${escapeHtml(compact(notice.deposit_amount))}</span>
      </div>
      <div class="notice-detail">
        ${noticeSection('标的与矿权', [
          ['公告文号', notice.notice_no],
          ['出让人', notice.transferor],
          ['交易平台', notice.trading_platform],
          ['矿权类型', notice.right_type],
          ['矿业权名称', notice.mining_right_name],
          ['矿业权编号', notice.mining_right_no],
          ['矿山名称', notice.mine_name],
          ['矿种', notice.mineral_type],
          ['位置', notice.location],
          ['面积', notice.area],
          ['拐点坐标', notice.coordinates],
          ['开采标高', notice.elevation],
          ['出让年限', notice.transfer_years],
          ['资源储量', notice.reserve_summary],
          ['开采方式', notice.mining_method],
          ['生产规模', notice.production_scale],
        ])}
        ${noticeSection('交易条件', [
          ['出让方式', notice.notice_type],
          ['起始价/起拍价', notice.starting_price],
          ['加价幅度', notice.bid_increment],
          ['是否有底价', notice.has_reserve_price],
          ['保证金金额', notice.deposit_amount],
          ['保证金缴纳方式', notice.deposit_method],
        ])}
        ${noticeSection('时间节点', [
          ['报名/申请时间', notice.registration_time],
          ['保证金截止', notice.deposit_deadline],
          ['拍卖/挂牌开始', notice.auction_start_time],
          ['拍卖/挂牌截止', notice.auction_end_time],
        ])}
        ${noticeSection('资格与手续', [
          ['竞买资格', notice.qualification_requirements],
          ['申请材料', notice.application_materials],
          ['付款要求', notice.payment_requirements],
          ['银行账户', notice.bank_account],
          ['联系人电话', notice.contact_info],
        ])}
        <section class="notice-section">
          <h4>风险与责任</h4>
          <div class="notice-field-grid">
            ${noticeField('净矿情况', notice.is_clean_transfer)}
            ${noticeField('责任说明', notice.responsibility_summary)}
            ${noticeField('风险摘要', notice.risk_summary)}
          </div>
          ${renderNoticeRisks(notice.risk_items)}
        </section>
      </div>
      <div class="notice-links">
        <a href="${escapeHtml(notice.url)}" target="_blank" rel="noreferrer">打开公告原文</a>
        <button class="ghost-btn compact" data-reanalyze-notice="${escapeHtml(notice.id)}">重新分析</button>
      </div>
    </article>
  `).join('') || '<p class="muted">暂无公告分析</p>';
}

async function fetchNotice(event) {
  event.preventDefault();
  if (!state.current) return;
  const url = $('#noticeUrl').value.trim();
  if (!url) {
    toast('请输入公告链接');
    return;
  }
  toast('正在抓取公告并调用 DeepSeek 分析');
  await api(`/api/projects/${state.current.id}/auction-notices/fetch`, { method: 'POST', body: JSON.stringify({ url }) });
  $('#noticeUrl').value = '';
  toast('公告已分析');
  await selectProject(state.current.id);
}

async function reanalyzeNotice(noticeId) {
  toast('正在重新分析公告');
  await api(`/api/auction-notices/${noticeId}/analyze`, { method: 'POST' });
  toast('公告已重新分析');
  await loadNotices();
}

function updateCreateButton() {
  $('#createProjectBtn').disabled = !$('#newProjectName').value.trim();
}

function keySourceLabel(source) {
  if (source === 'environment') return '环境变量';
  if (source === 'local') return '本地配置';
  return '未配置';
}

function renderSettingsState() {
  const settings = state.settings || {};
  const configured = Boolean(settings.deepseek_api_key_configured);
  const source = settings.deepseek_api_key_source || 'none';
  const badge = $('#deepseekStatusBadge');
  badge.textContent = configured ? '已配置' : '未配置';
  badge.className = `status-badge ${configured ? '' : 'status-badge-warning'}`;
  $('#deepseekModelStatus').textContent = settings.deepseek_model || 'deepseek-v4-flash';
  $('#deepseekKeySource').textContent = keySourceLabel(source);
  $('#deepseekKeyStatus').textContent = configured
    ? 'API Key 已配置。输入新 Key 后保存即可替换。'
    : '运行分析前需要配置 API Key。';
  $('#clearKeyBtn').disabled = source !== 'local';
}

async function loadSettings() {
  state.settings = await api('/api/settings');
  $('#deepseekBaseUrl').value = state.settings.deepseek_base_url || DEFAULT_DEEPSEEK_BASE_URL;
  $('#deepseekModel').value = state.settings.deepseek_model || 'deepseek-v4-flash';
  $('#deepseekApiKey').value = '';
  $('#deepseekApiKey').type = 'password';
  $('#toggleKeyBtn').textContent = '显示';
  $('#deepseekTestStatus').textContent = '';
  renderSettingsState();
}

async function openSettings() {
  await loadSettings();
  $('#settingsDialog').showModal();
}

async function saveSettings(event) {
  event.preventDefault();
  const payload = {
    deepseek_base_url: $('#deepseekBaseUrl').value.trim() || DEFAULT_DEEPSEEK_BASE_URL,
    deepseek_model: $('#deepseekModel').value,
  };
  const key = $('#deepseekApiKey').value.trim();
  if (key) payload.deepseek_api_key = key;
  state.settings = await api('/api/settings', { method: 'POST', body: JSON.stringify(payload) });
  $('#settingsDialog').close();
  toast('DeepSeek 设置已保存');
}

async function testSettings() {
  const button = $('#testSettingsBtn');
  const status = $('#deepseekTestStatus');
  const payload = {
    deepseek_base_url: $('#deepseekBaseUrl').value.trim() || DEFAULT_DEEPSEEK_BASE_URL,
    deepseek_model: $('#deepseekModel').value,
  };
  const key = $('#deepseekApiKey').value.trim();
  if (key) payload.deepseek_api_key = key;
  button.disabled = true;
  status.textContent = '测试中...';
  try {
    const result = await api('/api/settings/test', { method: 'POST', body: JSON.stringify(payload) });
    status.textContent = result.message || (result.ok ? '连接正常' : '连接失败');
    toast(result.ok ? 'DeepSeek 连接正常' : `DeepSeek 连接失败：${status.textContent}`);
  } finally {
    button.disabled = false;
  }
}

async function clearDeepseekKey() {
  if (state.settings?.deepseek_api_key_source === 'environment') {
    toast('API Key 来自环境变量，不能在页面清除');
    return;
  }
  if (!state.settings?.deepseek_api_key_configured) return;
  if (!confirm('确定清除本地保存的 DeepSeek API Key？')) return;
  state.settings = await api('/api/settings', {
    method: 'POST',
    body: JSON.stringify({
      deepseek_base_url: $('#deepseekBaseUrl').value.trim() || DEFAULT_DEEPSEEK_BASE_URL,
      deepseek_model: $('#deepseekModel').value,
      clear_deepseek_api_key: true,
    }),
  });
  $('#deepseekApiKey').value = '';
  $('#deepseekTestStatus').textContent = '';
  renderSettingsState();
  toast('本地 API Key 已清除');
}

function toggleKeyVisibility() {
  const input = $('#deepseekApiKey');
  const visible = input.type === 'text';
  input.type = visible ? 'password' : 'text';
  $('#toggleKeyBtn').textContent = visible ? '显示' : '隐藏';
}

function isLikelyLonLat(lon, lat) {
  return lon >= -180 && lon <= 180 && lat >= -85 && lat <= 85;
}

function parseCoordinateText(text) {
  if (!text) return [];
  const values = Array.from(String(text).matchAll(/-?\d+(?:\.\d+)?/g), (match) => Number(match[0]))
    .filter((value) => Number.isFinite(value));
  const points = [];
  const addPoint = (point) => {
    const duplicate = points.some((item) => Math.abs(item.lon - point.lon) < 1e-8 && Math.abs(item.lat - point.lat) < 1e-8);
    if (!duplicate) points.push(point);
  };
  if (values.length >= 6) {
    for (let i = 0; i + 2 < values.length; i += 3) {
      const [id, lon, lat] = [values[i], values[i + 1], values[i + 2]];
      if (Number.isInteger(id) && id >= 0 && id < 10000 && isLikelyLonLat(lon, lat)) {
        addPoint({ id: String(id), lon, lat });
      } else if (Number.isInteger(id) && id >= 0 && id < 10000 && isLikelyLonLat(lat, lon)) {
        addPoint({ id: String(id), lon: lat, lat: lon });
      }
    }
    if (points.length >= 2) return points;
  }
  for (let i = 0; i + 1 < values.length; i += 2) {
    const first = values[i];
    const second = values[i + 1];
    if (isLikelyLonLat(first, second)) addPoint({ id: String(points.length + 1), lon: first, lat: second });
    else if (isLikelyLonLat(second, first)) addPoint({ id: String(points.length + 1), lon: second, lat: first });
  }
  return points;
}

function mapFeatures() {
  return state.notices.map((notice) => {
    const coordMatch = (notice.raw_text || '').match(/(?:区域坐标|拐点坐标|坐标)[\s\S]{0,1200}/);
    const points = parseCoordinateText(notice.coordinates || coordMatch?.[0] || '');
    return { notice, points };
  }).filter((feature) => feature.points.length >= 1);
}

function lonLatToWorld(lon, lat, zoom) {
  const size = 256 * (2 ** zoom);
  const safeLat = clamp(lat, -85, 85);
  const sin = Math.sin((safeLat * Math.PI) / 180);
  return {
    x: ((lon + 180) / 360) * size,
    y: (0.5 - Math.log((1 + sin) / (1 - sin)) / (4 * Math.PI)) * size,
  };
}

function boundsForFeatures(features) {
  const allPoints = features.flatMap((feature) => feature.points);
  return allPoints.reduce((bounds, point) => ({
    minLon: Math.min(bounds.minLon, point.lon),
    maxLon: Math.max(bounds.maxLon, point.lon),
    minLat: Math.min(bounds.minLat, point.lat),
    maxLat: Math.max(bounds.maxLat, point.lat),
  }), { minLon: 180, maxLon: -180, minLat: 90, maxLat: -90 });
}

function mapViewForFeatures(features, width, height) {
  const bounds = boundsForFeatures(features);
  const center = {
    lon: (bounds.minLon + bounds.maxLon) / 2,
    lat: (bounds.minLat + bounds.maxLat) / 2,
  };
  if (features.flatMap((feature) => feature.points).length < 2) {
    return { center, zoom: 12, bounds };
  }
  const paddedWidth = Math.max(260, width - 120);
  const paddedHeight = Math.max(220, height - 120);
  let zoom = 4;
  for (let candidate = 16; candidate >= 4; candidate -= 1) {
    const northWest = lonLatToWorld(bounds.minLon, bounds.maxLat, candidate);
    const southEast = lonLatToWorld(bounds.maxLon, bounds.minLat, candidate);
    if (Math.abs(southEast.x - northWest.x) <= paddedWidth && Math.abs(southEast.y - northWest.y) <= paddedHeight) {
      zoom = candidate;
      break;
    }
  }
  return { center, zoom, bounds };
}

function pointToScreen(point, view) {
  const world = lonLatToWorld(point.lon, point.lat, view.zoom);
  const center = lonLatToWorld(view.center.lon, view.center.lat, view.zoom);
  return {
    x: world.x - center.x + view.width / 2,
    y: world.y - center.y + view.height / 2,
  };
}

function renderMapTiles(view) {
  const layer = $('#mapTiles');
  layer.innerHTML = '';
  const tileSize = 256;
  const tilesPerAxis = 2 ** view.zoom;
  const center = lonLatToWorld(view.center.lon, view.center.lat, view.zoom);
  const topLeft = { x: center.x - view.width / 2, y: center.y - view.height / 2 };
  const minTileX = Math.floor(topLeft.x / tileSize);
  const maxTileX = Math.floor((topLeft.x + view.width) / tileSize);
  const minTileY = Math.floor(topLeft.y / tileSize);
  const maxTileY = Math.floor((topLeft.y + view.height) / tileSize);
  for (let x = minTileX; x <= maxTileX; x += 1) {
    for (let y = minTileY; y <= maxTileY; y += 1) {
      if (y < 0 || y >= tilesPerAxis) continue;
      const wrappedX = ((x % tilesPerAxis) + tilesPerAxis) % tilesPerAxis;
      const img = document.createElement('img');
      img.alt = '';
      img.loading = 'lazy';
      img.src = `https://tile.openstreetmap.org/${view.zoom}/${wrappedX}/${y}.png`;
      img.style.left = `${Math.round(x * tileSize - topLeft.x)}px`;
      img.style.top = `${Math.round(y * tileSize - topLeft.y)}px`;
      layer.appendChild(img);
    }
  }
}

function renderMapOverlay(features, view) {
  const svg = $('#mapOverlay');
  svg.textContent = '';
  svg.setAttribute('viewBox', `0 0 ${view.width} ${view.height}`);
  const ns = 'http://www.w3.org/2000/svg';
  features.forEach((feature, index) => {
    const projected = feature.points.map((point) => ({ ...point, ...pointToScreen(point, view) }));
    if (projected.length >= 3) {
      const polygon = document.createElementNS(ns, 'polygon');
      polygon.setAttribute('points', projected.map((point) => `${point.x},${point.y}`).join(' '));
      polygon.setAttribute('class', `mine-polygon mine-polygon-${index % 4}`);
      svg.appendChild(polygon);
    }
    projected.forEach((point) => {
      const circle = document.createElementNS(ns, 'circle');
      circle.setAttribute('cx', point.x);
      circle.setAttribute('cy', point.y);
      circle.setAttribute('r', '5');
      circle.setAttribute('class', 'mine-point');
      svg.appendChild(circle);
      const label = document.createElementNS(ns, 'text');
      label.setAttribute('x', point.x + 7);
      label.setAttribute('y', point.y - 7);
      label.setAttribute('class', 'mine-point-label');
      label.textContent = point.id;
      svg.appendChild(label);
    });
    const center = projected.reduce((sum, point) => ({ x: sum.x + point.x, y: sum.y + point.y }), { x: 0, y: 0 });
    center.x /= projected.length;
    center.y /= projected.length;
    const name = document.createElementNS(ns, 'text');
    name.setAttribute('x', center.x);
    name.setAttribute('y', center.y);
    name.setAttribute('class', 'mine-name-label');
    name.textContent = feature.notice.mine_name || feature.notice.mining_right_name || '矿区范围';
    svg.appendChild(name);
  });
}

function renderMapInfo(features, view) {
  const primary = features[0];
  const bounds = view.bounds;
  const totalPoints = features.reduce((sum, feature) => sum + feature.points.length, 0);
  $('#mapSummary').textContent = [
    primary.notice.location ? `位置：${primary.notice.location}` : '',
    primary.notice.area ? `面积：${primary.notice.area}` : '',
    `中心：${view.center.lon.toFixed(6)}, ${view.center.lat.toFixed(6)}`,
    `范围：${bounds.minLon.toFixed(6)}-${bounds.maxLon.toFixed(6)} / ${bounds.minLat.toFixed(6)}-${bounds.maxLat.toFixed(6)}`,
    `坐标点：${totalPoints} 个`,
  ].filter(Boolean).join('；');
  $('#mapPoints').innerHTML = primary.points.map((point) => `
    <div><span>${escapeHtml(point.id)}</span><strong>${point.lon.toFixed(7)}, ${point.lat.toFixed(7)}</strong></div>
  `).join('');
}

function renderMapSummary() {
  const shell = $('.map-shell');
  const features = mapFeatures();
  const tiles = $('#mapTiles');
  const overlay = $('#mapOverlay');
  if (!features.length || !shell) {
    $('#mapSummary').textContent = '暂无坐标数据';
    $('#mapPoints').innerHTML = '';
    if (tiles) tiles.innerHTML = '';
    if (overlay) overlay.textContent = '';
    return;
  }
  const width = Math.max(320, shell.clientWidth);
  const height = Math.max(360, shell.clientHeight);
  const view = state.mapView || mapViewForFeatures(features, width, height);
  state.mapView = { ...view, width, height };
  renderMapTiles(state.mapView);
  renderMapOverlay(features, state.mapView);
  renderMapInfo(features, state.mapView);
}

function fitMapToData() {
  state.mapView = null;
  renderMapSummary();
}

async function loadReports() {
  if (!state.current) return;
  const data = await api(`/api/projects/${state.current.id}/reports`);
  state.reports = data.items || [];
  renderReports();
}

function renderReports() {
  $('#reportsList').innerHTML = state.reports.map((report) => `
    <article class="report-item">
      <div>
        <strong>${report.title}</strong>
        <p>${report.generated_at}</p>
      </div>
      <a class="primary-btn compact" href="/api/reports/${report.id}/download">下载</a>
    </article>
  `).join('') || '<p class="muted">暂无报告</p>';
}

async function generateReport() {
  if (!state.current) return;
  const report = await api(`/api/projects/${state.current.id}/reports/summary`, { method: 'POST' });
  toast('摘要已生成');
  await loadReports();
  window.open(`/api/reports/${report.id}/download`, '_blank');
}

function switchTab(tab) {
  state.activeTab = tab;
  $$('.tab').forEach((node) => node.classList.toggle('active', node.dataset.tab === tab));
  $$('.tab-content').forEach((node) => node.classList.toggle('active', node.id === `tab-${tab}`));
  if (tab === 'map') {
    window.requestAnimationFrame(fitMapToData);
  }
}

function bindEvents() {
  $('#newProjectBtn').addEventListener('click', () => {
    $('#projectDialogForm').reset();
    updateCreateButton();
    $('#projectDialog').showModal();
  });
  $('#projectDialogForm').addEventListener('submit', (event) => runAction(() => createProject(event)));
  $('#newProjectName').addEventListener('input', updateCreateButton);
  $('#cancelProjectBtn').addEventListener('click', () => $('#projectDialog').close());
  $('#settingsBtn').addEventListener('click', () => runAction(openSettings));
  $('#settingsForm').addEventListener('submit', (event) => runAction(() => saveSettings(event)));
  $('#cancelSettingsBtn').addEventListener('click', () => $('#settingsDialog').close());
  $('#resetBaseUrlBtn').addEventListener('click', () => {
    $('#deepseekBaseUrl').value = DEFAULT_DEEPSEEK_BASE_URL;
  });
  $('#toggleKeyBtn').addEventListener('click', toggleKeyVisibility);
  $('#clearKeyBtn').addEventListener('click', () => runAction(clearDeepseekKey));
  $('#testSettingsBtn').addEventListener('click', () => runAction(testSettings));
  $('#saveProjectBtn').addEventListener('click', saveProject);
  $('#deleteProjectBtn').addEventListener('click', () => runAction(deleteCurrentProject));
  $('#refreshBtn').addEventListener('click', () => loadProjects());
  $('#projectSearch').addEventListener('input', renderProjectList);
  $('#uploadForm').addEventListener('submit', (event) => runAction(() => uploadFiles(event)));
  $('#runAnalysisBtn').addEventListener('click', () => runAction(runAnalysis));
  $('#noticeForm').addEventListener('submit', (event) => runAction(() => fetchNotice(event)));
  $('#generateReportBtn').addEventListener('click', () => runAction(generateReport));
  $('#fitMapBtn').addEventListener('click', fitMapToData);
  window.addEventListener('resize', () => {
    if (state.activeTab === 'map') window.requestAnimationFrame(renderMapSummary);
  });
  $('#tabs').addEventListener('click', (event) => {
    const button = event.target.closest('[data-tab]');
    if (button) switchTab(button.dataset.tab);
  });
  document.body.addEventListener('click', (event) => runAction(async () => {
    const projectButton = event.target.closest('[data-project-id]');
    if (projectButton) await selectProject(projectButton.dataset.projectId);

    const parseButton = event.target.closest('[data-parse-file]');
    if (parseButton) await parseFile(parseButton.dataset.parseFile);

    const deleteButton = event.target.closest('[data-delete-file]');
    if (deleteButton && confirm('确定删除这个文件？')) await deleteFile(deleteButton.dataset.deleteFile);

    const reanalyzeButton = event.target.closest('[data-reanalyze-notice]');
    if (reanalyzeButton) await reanalyzeNotice(reanalyzeButton.dataset.reanalyzeNotice);

    const saveButton = event.target.closest('[data-save-field]');
    if (saveButton) await saveField(saveButton.dataset.saveField);

    const ignoreButton = event.target.closest('[data-ignore-risk]');
    if (ignoreButton) await ignoreRisk(ignoreButton.dataset.ignoreRisk);
  }));
}

async function runAction(action) {
  try {
    await action();
  } catch (error) {
    toast(error.message || String(error));
  }
}

async function boot() {
  bindEvents();
  try {
    await loadProjects();
  } catch (error) {
    toast(error.message);
  }
}

boot();
