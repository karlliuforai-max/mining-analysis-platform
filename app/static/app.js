const state = {
  projects: [],
  current: null,
  files: [],
  fields: [],
  resources: [],
  risks: [],
  notices: [],
  documentCoordinates: [],
  mapGeometries: [],
  reports: [],
  settings: null,
  activeTab: 'overview',
  mapView: null,
  mapLayer: 'street',
  mapDrag: null,
  mapLastWheelAt: 0,
  mapPanelCollapsed: true,
  analysisBusy: false,
};

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));
const DEFAULT_DEEPSEEK_BASE_URL = 'https://api.deepseek.com';
const MAP_TILE_SIZE = 256;
const MAP_MIN_ZOOM = 3;
const MAP_MAX_ZOOM = 19;
const MAP_TILE_PROVIDERS = {
  street: {
    attribution: '底图 © OpenStreetMap contributors',
    url: (zoom, x, y) => `https://tile.openstreetmap.org/${zoom}/${x}/${y}.png`,
  },
  satellite: {
    attribution: '影像 © Esri, Maxar, Earthstar Geographics and the GIS User Community',
    url: (zoom, x, y) => `https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/${zoom}/${y}/${x}`,
  },
};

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

function toast(message, options = {}) {
  const node = $('#toast');
  node.textContent = message;
  node.classList.remove('hidden');
  clearTimeout(window.__toastTimer);
  if (!options.sticky) {
    window.__toastTimer = setTimeout(() => node.classList.add('hidden'), 2600);
  }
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

const FIELD_GROUPS = [
  { title: '矿权相关', keys: ['mine_name', 'right_type', 'location', 'area', 'mining_elevation', 'coordinates', 'coordinate_system'] },
  { title: '编制相关', keys: ['report_name', 'compiler', 'client', 'report_date'] },
  { title: '矿山条件', keys: ['exploration_level', 'mining_method', 'production_scale', 'service_life', 'recoverable_reserve'] },
  { title: '资源量相关', keys: ['mineral_type', 'resource_summary'] },
  { title: '矿石品质', keys: ['average_grade'] },
  { title: '选矿工艺', keys: ['processing_method'] },
  { title: '水工环条件', keys: ['hydrogeology', 'engineering_geology', 'environmental_geology'] },
  { title: '证照资料', keys: ['right_no', 'valid_until'] },
];

const FIELD_GROUP_BY_KEY = FIELD_GROUPS.reduce((acc, group, groupIndex) => {
  group.keys.forEach((key, keyIndex) => {
    if (!acc[key]) acc[key] = { title: group.title, groupIndex, keyIndex };
  });
  return acc;
}, {});

const RESOURCE_CATEGORY_LABELS = {
  measured: '探明资源量',
  controlled: '控制资源量',
  inferred: '推断资源量',
  total: '合计',
  unknown: '未分类',
};

function resourceCategoryLabel(value) {
  return RESOURCE_CATEGORY_LABELS[value] || compact(value);
}

function resourceAmount(item) {
  return item.ore_amount || item.mineral_amount || item.metal_amount || '';
}

function resourceMetalOrMineral(item) {
  return item.metal_amount || item.mineral_amount || '';
}

function resourceQuoteText(item) {
  const refs = item.source_refs;
  if (Array.isArray(refs)) return refs.map((ref) => ref.quote || ref.text || '').join(' ');
  if (typeof refs === 'string') return refs;
  return '';
}

function baseResourceScope(item) {
  const explicit = String(item.resource_scope || '').trim();
  if (explicit) return explicit;
  const text = resourceQuoteText(item);
  if (/采矿权范围内|采矿权内|采矿许可证范围内|矿权范围内/.test(text)) return '采矿权范围内';
  if (/全矿区范围内|全矿区/.test(text)) return '全矿区范围内';
  if (/矿区范围内|矿区内/.test(text)) return '矿区范围内';
  if (/资源量估算范围|估算范围/.test(text)) return '资源量估算范围';
  if (/保有/.test(String(item.data_scope || '') + text)) return '保有资源量';
  return '未标明';
}

function resourceScope(item) {
  return item.__resourceScope || baseResourceScope(item);
}

function resourceScopeRank(scope) {
  if (/采矿权范围|采矿权内|矿权范围/.test(scope)) return 1;
  if (/矿区范围|矿区内/.test(scope) && !/全矿区/.test(scope)) return 2;
  if (/全矿区/.test(scope)) return 3;
  if (/估算范围/.test(scope)) return 4;
  return 9;
}

function resourceNumericAmount(item) {
  const match = String(resourceAmount(item)).replace(/,/g, '').match(/-?\d+(?:\.\d+)?/);
  return match ? Number(match[0]) : null;
}

function annotatedResources() {
  const resources = state.resources.map((item) => ({ ...item, __resourceScope: baseResourceScope(item) }));
  const totals = resources.filter((item) => item.resource_category === 'total' && resourceScopeRank(resourceScope(item)) < 9);
  resources.forEach((item) => {
    if (item.resource_category === 'total' || resourceScopeRank(resourceScope(item)) < 9) return;
    const amount = resourceNumericAmount(item);
    if (!Number.isFinite(amount)) return;
    for (const total of totals) {
      const totalAmount = resourceNumericAmount(total);
      if (!Number.isFinite(totalAmount)) continue;
      const scope = resourceScope(total);
      const siblingSum = resources
        .filter((candidate) => candidate !== item && candidate.resource_category !== 'total' && resourceScope(candidate) === scope)
        .reduce((sum, candidate) => sum + (resourceNumericAmount(candidate) || 0), 0);
      if (Math.abs((siblingSum + amount) - totalAmount) < 0.05) {
        item.__resourceScope = scope;
        break;
      }
    }
  });
  return resources;
}

function overviewResources() {
  const resources = sortedResources();
  if (!resources.length) return [];
  const bestRank = Math.min(...resources.map((item) => resourceScopeRank(resourceScope(item))));
  return resources.filter((item) => resourceScopeRank(resourceScope(item)) === bestRank);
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
    <button class="project-item ${state.current?.id === project.id ? 'active' : ''}" data-project-id="${escapeHtml(project.id)}">
      <strong>${escapeHtml(compact(project.name))}</strong>
      <span>${escapeHtml(compact(project.mineral_type))} · ${escapeHtml(compact(project.risk_level, '未评估'))}风险</span>
      <span>${escapeHtml(compact(project.location))}</span>
    </button>
  `).join('') || '<p class="muted">暂无项目</p>';
}

async function selectProject(projectId) {
  state.current = await api(`/api/projects/${projectId}`);
  state.files = [];
  state.fields = [];
  state.resources = [];
  state.risks = [];
  state.notices = [];
  state.documentCoordinates = [];
  state.mapGeometries = [];
  state.reports = [];
  state.mapView = null;
  renderCurrent();
  await Promise.all([loadFiles(), loadFields(), loadResources(), loadRisks(), loadNotices(), loadDocumentCoordinates(), loadMapGeometries(), loadReports()]);
  if (state.activeTab === 'map') renderMapSummary();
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
  renderOverviewResources();
  renderAnalysisBusy();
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
  state.documentCoordinates = [];
  state.mapGeometries = [];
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
      <td>${escapeHtml(file.file_name)}</td>
      <td>${escapeHtml(compact(file.document_type))}</td>
      <td>${escapeHtml(formatSize(file.file_size))}</td>
      <td>${escapeHtml(compact(file.parse_status))}</td>
      <td>${escapeHtml(file.page_count || 0)}</td>
      <td>
        <button class="ghost-btn compact" data-parse-file="${escapeHtml(file.id)}">解析</button>
        <button class="danger-btn compact" data-delete-file="${escapeHtml(file.id)}">删除</button>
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
  if (state.activeTab === 'map') renderMapSummary();
}

function renderFields() {
  const container = $('#fieldsGroups');
  if (!state.fields.length) {
    container.innerHTML = '<p class="muted">暂无分析字段</p>';
    return;
  }
  const groups = new Map();
  state.fields.forEach((field) => {
    const meta = FIELD_GROUP_BY_KEY[field.field_key] || { title: '其他', groupIndex: FIELD_GROUPS.length, keyIndex: 999 };
    const items = groups.get(meta.title) || { meta, fields: [] };
    items.fields.push({ ...field, __order: meta.keyIndex });
    groups.set(meta.title, items);
  });
  container.innerHTML = Array.from(groups.values())
    .sort((left, right) => left.meta.groupIndex - right.meta.groupIndex)
    .map((group) => `
      <section class="analysis-field-group">
        <h5>${escapeHtml(group.meta.title)}</h5>
        <div class="table-wrap">
          <table>
            <thead><tr><th>字段</th><th>采用值</th><th>置信度</th><th>操作</th></tr></thead>
            <tbody>
              ${group.fields
                .sort((left, right) => left.__order - right.__order || String(left.field_label).localeCompare(String(right.field_label), 'zh-CN'))
                .map((field) => `
                  <tr>
                    <td>${escapeHtml(field.field_label)}</td>
                    <td><textarea rows="2" data-field-value="${escapeHtml(field.id)}">${escapeHtml(field.final_value || '')}</textarea></td>
                    <td>${escapeHtml(`${Math.round((field.confidence || 0) * 100)}%`)}</td>
                    <td><button class="ghost-btn compact" data-save-field="${escapeHtml(field.id)}">保存</button></td>
                  </tr>
                `).join('')}
            </tbody>
          </table>
        </div>
      </section>
    `).join('');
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
  renderOverviewResources();
}

function sortedResources() {
  const order = { measured: 1, controlled: 2, inferred: 3, total: 4 };
  return annotatedResources().sort((left, right) => (
    resourceScopeRank(resourceScope(left)) - resourceScopeRank(resourceScope(right))
    || resourceScope(left).localeCompare(resourceScope(right), 'zh-CN')
    || (order[left.resource_category] || 99) - (order[right.resource_category] || 99)
    || String(left.resource_code || '').localeCompare(String(right.resource_code || ''), 'zh-CN')
  ));
}

function renderOverviewResources() {
  const table = $('#overviewResourcesTable');
  if (!table) return;
  const resources = overviewResources();
  table.innerHTML = resources.map((item) => `
    <tr>
      <td>${escapeHtml(resourceScope(item))}</td>
      <td>${escapeHtml(resourceCategoryLabel(item.resource_category))}</td>
      <td>${escapeHtml(compact(item.resource_code))}</td>
      <td>${escapeHtml(compact(resourceAmount(item)))}</td>
      <td>${escapeHtml(compact(item.grade))}</td>
      <td>${escapeHtml(compact(resourceMetalOrMineral(item)))}</td>
      <td>${escapeHtml(compact(item.data_scope))}</td>
    </tr>
  `).join('') || '<tr><td colspan="7" class="muted">暂无资源量数据</td></tr>';
}

function renderResources() {
  $('#resourcesTable').innerHTML = sortedResources().map((item) => `
    <tr>
      <td>${escapeHtml(compact(item.mineral_name))}</td>
      <td>${escapeHtml(resourceScope(item))}</td>
      <td>${escapeHtml(resourceCategoryLabel(item.resource_category))}</td>
      <td>${escapeHtml(compact(item.resource_code))}</td>
      <td>${escapeHtml(compact(resourceAmount(item)))}</td>
      <td>${escapeHtml(compact(item.grade))}</td>
      <td>${escapeHtml(compact(resourceMetalOrMineral(item)))}</td>
      <td>${escapeHtml(compact(item.data_scope))}</td>
    </tr>
  `).join('') || '<tr><td colspan="8" class="muted">暂无资源量数据</td></tr>';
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
          <strong>${escapeHtml(risk.title)}</strong>
          <p>${escapeHtml(compact(risk.description))}</p>
        </div>
        <span class="level ${riskClass(risk.level)}">${escapeHtml(risk.level)}</span>
      </header>
      <p>${escapeHtml(compact(risk.suggestion))}</p>
      <button class="ghost-btn compact" data-ignore-risk="${escapeHtml(risk.id)}">忽略</button>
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
  if (state.analysisBusy) return;
  state.analysisBusy = true;
  renderAnalysisBusy();
  toast('DeepSeek 分析中，请稍候...', { sticky: true });
  try {
    const result = await api(`/api/projects/${state.current.id}/analysis/geology`, { method: 'POST' });
    toast(`DeepSeek 分析完成：字段 ${result.fields}，资源量 ${result.resources}，风险 ${result.risks}，坐标 ${result.geometries || 0}`);
    await selectProject(state.current.id);
  } finally {
    state.analysisBusy = false;
    renderAnalysisBusy();
  }
}

function renderAnalysisBusy() {
  const button = $('#runAnalysisBtn');
  if (!button) return;
  button.disabled = state.analysisBusy;
  button.textContent = state.analysisBusy ? 'DeepSeek分析中...' : '运行分析';
}

async function loadNotices() {
  if (!state.current) return;
  const data = await api(`/api/projects/${state.current.id}/auction-notices`);
  state.notices = data.items || [];
  state.mapView = null;
  renderNotices();
  renderMapSummary();
}

async function loadDocumentCoordinates() {
  if (!state.current) return;
  const data = await api(`/api/projects/${state.current.id}/document-coordinates`);
  state.documentCoordinates = data.items || [];
  if (state.activeTab === 'map') renderMapSummary();
}

async function loadMapGeometries() {
  if (!state.current) return;
  const data = await api(`/api/projects/${state.current.id}/map-geometries`);
  state.mapGeometries = data.items || [];
  state.mapView = null;
  if (state.activeTab === 'map') renderMapSummary();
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

function isLikelyParsedLonLat(lon, lat) {
  return isLikelyLonLat(lon, lat) && (Math.abs(lon) > 10 || Math.abs(lat) > 10);
}

function isLikelyProjectedXY(x, y) {
  return x >= 1500000 && x <= 6000000 && y >= 10000000 && y <= 50000000;
}

function ellipsoidForCoordinateSystem(coordinateSystem = '') {
  if (/北京|1954|54/.test(coordinateSystem)) return { a: 6378245, f: 1 / 298.3 };
  if (/西安|1980|80/.test(coordinateSystem)) return { a: 6378140, f: 1 / 298.257 };
  return { a: 6378137, f: 1 / 298.257222101 };
}

function centralMeridianForZone(zone, coordinateSystem = '') {
  if (zone <= 23 || /北京|1954|54/.test(coordinateSystem)) return zone * 6 - 3;
  return zone * 3;
}

function projectedToLonLat(x, y, coordinateSystem = '') {
  const zone = Math.floor(y / 1000000);
  if (zone < 13 || zone > 45) return null;
  const falseEasting = y - zone * 1000000;
  const easting = falseEasting - 500000;
  const centralMeridian = centralMeridianForZone(zone, coordinateSystem);
  const { a, f } = ellipsoidForCoordinateSystem(coordinateSystem);
  const e2 = f * (2 - f);
  const ep2 = e2 / (1 - e2);
  const mu = x / (a * (1 - e2 / 4 - (3 * e2 ** 2) / 64 - (5 * e2 ** 3) / 256));
  const e1 = (1 - Math.sqrt(1 - e2)) / (1 + Math.sqrt(1 - e2));
  const fp = mu
    + (3 * e1 / 2 - 27 * e1 ** 3 / 32) * Math.sin(2 * mu)
    + (21 * e1 ** 2 / 16 - 55 * e1 ** 4 / 32) * Math.sin(4 * mu)
    + (151 * e1 ** 3 / 96) * Math.sin(6 * mu)
    + (1097 * e1 ** 4 / 512) * Math.sin(8 * mu);
  const sinFp = Math.sin(fp);
  const cosFp = Math.cos(fp);
  const tanFp = Math.tan(fp);
  const c1 = ep2 * cosFp ** 2;
  const t1 = tanFp ** 2;
  const n1 = a / Math.sqrt(1 - e2 * sinFp ** 2);
  const r1 = (a * (1 - e2)) / ((1 - e2 * sinFp ** 2) ** 1.5);
  const d = easting / n1;
  const latRad = fp - (n1 * tanFp / r1) * (
    d ** 2 / 2
    - (5 + 3 * t1 + 10 * c1 - 4 * c1 ** 2 - 9 * ep2) * d ** 4 / 24
    + (61 + 90 * t1 + 298 * c1 + 45 * t1 ** 2 - 252 * ep2 - 3 * c1 ** 2) * d ** 6 / 720
  );
  const lonRad = (centralMeridian * Math.PI) / 180 + (
    d
    - (1 + 2 * t1 + c1) * d ** 3 / 6
    + (5 - 2 * c1 + 28 * t1 - 3 * c1 ** 2 + 8 * ep2 + 24 * t1 ** 2) * d ** 5 / 120
  ) / cosFp;
  const lon = (lonRad * 180) / Math.PI;
  const lat = (latRad * 180) / Math.PI;
  return isLikelyLonLat(lon, lat) ? { lon, lat } : null;
}

function pointFromNumberTriple(id, first, second, coordinateSystem = '') {
  if (!Number.isInteger(id) || id <= 0 || id > 999) return null;
  if (isLikelyParsedLonLat(first, second)) return { id: String(id), lon: first, lat: second };
  if (isLikelyParsedLonLat(second, first)) return { id: String(id), lon: second, lat: first };
  if (isLikelyProjectedXY(first, second)) {
    const converted = projectedToLonLat(first, second, coordinateSystem);
    if (converted) return { id: String(id), ...converted, converted: true };
  }
  return null;
}

function numericValues(text) {
  return Array.from(String(text).matchAll(/-?\d+(?:\.\d+)?/g), (match) => Number(match[0]))
    .filter((value) => Number.isFinite(value));
}

function bestNumberedPointGroup(values, coordinateSystem = '') {
  let best = [];
  let bestScore = -1;
  for (let offset = 0; offset < 3; offset += 1) {
    const group = [];
    for (let i = offset; i + 2 < values.length; i += 3) {
      const point = pointFromNumberTriple(values[i], values[i + 1], values[i + 2], coordinateSystem);
      if (point) group.push(point);
    }
    const smallIds = group.filter((point) => Number(point.id) <= 200).length;
    const converted = group.filter((point) => point.converted).length;
    const score = group.length * 10 + smallIds * 3 + converted * 2;
    if (score > bestScore) {
      best = group;
      bestScore = score;
    }
  }
  return best.sort((left, right) => Number(left.id) - Number(right.id));
}

function addUniquePoint(target, point) {
  const duplicate = target.some((item) => (
    item.id === point.id
    || (Math.abs(item.lon - point.lon) < 1e-8 && Math.abs(item.lat - point.lat) < 1e-8)
  ));
  if (!duplicate) target.push(point);
}

function parseNumberedCoordinateRows(text, coordinateSystem = '') {
  const points = [];
  let inCoordinateBlock = false;
  String(text).split(/\n+/).forEach((line) => {
    const isHeaderLine = /坐标表|拐点号|序号\s*[| ]+X|经度|纬度|东经|北纬|X\s*[（(]?m[）)]?\s*[| ]+Y/i.test(line);
    if (isHeaderLine) {
      inCoordinateBlock = true;
    }
    const values = numericValues(line);
    if (values.length < 3) return;
    const linePoints = bestNumberedPointGroup(values, coordinateSystem || text);
    if (!linePoints.length) return;
    const hasConvertedCoordinate = linePoints.some((point) => point.converted);
    const hasExplicitCoordinateSeparators = /[|,]/.test(line) || /，\s*-?\d/.test(line) || /经度|纬度|东经|北纬/.test(line);
    if (!hasConvertedCoordinate && !inCoordinateBlock && !hasExplicitCoordinateSeparators) return;
    linePoints.forEach((point) => addUniquePoint(points, point));
  });
  return points.sort((left, right) => Number(left.id) - Number(right.id));
}

function decimalFromDms(degrees, minutes = 0, seconds = 0) {
  const sign = degrees < 0 ? -1 : 1;
  return sign * (Math.abs(degrees) + minutes / 60 + seconds / 3600);
}

function parseDmsValues(text) {
  const dmsPattern = /(-?\d{1,3})\s*(?:°|度)\s*(\d{1,2})?\s*(?:′|'|’|分)?\s*(\d{1,2}(?:\.\d+)?)?\s*(?:″|"|”|秒)?/g;
  return Array.from(String(text).matchAll(dmsPattern), (match) => decimalFromDms(
    Number(match[1]),
    Number(match[2] || 0),
    Number(match[3] || 0),
  )).filter((value) => Number.isFinite(value));
}

function parseCoordinateText(text, coordinateSystem = '') {
  if (!text) return [];
  const rawText = String(text);
  const numberedRowPoints = parseNumberedCoordinateRows(rawText, coordinateSystem);
  if (numberedRowPoints.length >= 2) return numberedRowPoints;

  const dmsValues = /东经|北纬|经度|纬度|经纬度/i.test(rawText) ? parseDmsValues(rawText) : [];
  if (dmsValues.length >= 2) {
    const dmsPoints = [];
    const addDmsPoint = (point) => {
      addUniquePoint(dmsPoints, point);
    };
    for (let i = 0; i + 1 < dmsValues.length; i += 2) {
      const first = dmsValues[i];
      const second = dmsValues[i + 1];
      if (isLikelyParsedLonLat(first, second)) addDmsPoint({ id: String(dmsPoints.length + 1), lon: first, lat: second });
      else if (isLikelyParsedLonLat(second, first)) addDmsPoint({ id: String(dmsPoints.length + 1), lon: second, lat: first });
    }
    if (dmsPoints.length >= 1) return dmsPoints;
  }
  const values = numericValues(text);
  const points = [];
  if (values.length >= 6) {
    bestNumberedPointGroup(values, coordinateSystem || rawText).forEach((point) => addUniquePoint(points, point));
    if (points.length >= 2) return points;
  }
  for (let i = 0; i + 1 < values.length; i += 2) {
    const first = values[i];
    const second = values[i + 1];
    if (isLikelyParsedLonLat(first, second)) addUniquePoint(points, { id: String(points.length + 1), lon: first, lat: second });
    else if (isLikelyParsedLonLat(second, first)) addUniquePoint(points, { id: String(points.length + 1), lon: second, lat: first });
  }
  return points;
}

function normalizedGeometryPoints(value) {
  let data = value;
  if (typeof data === 'string') {
    try {
      data = JSON.parse(data);
    } catch {
      data = null;
    }
  }
  const points = Array.isArray(data) ? data : data?.points;
  if (!Array.isArray(points)) return [];
  return points.map((point, index) => ({
    id: String(point.id || index + 1),
    lon: Number(point.lon),
    lat: Number(point.lat),
    converted: Boolean(point.converted),
    sourceFormat: point.source_format || '',
  })).filter((point) => Number.isFinite(point.lon) && Number.isFinite(point.lat) && isLikelyLonLat(point.lon, point.lat));
}

function mapCoordinateSources() {
  const geometrySources = state.mapGeometries.map((geometry) => ({
    id: geometry.id,
    sourceType: geometry.source_type || '资料',
    name: geometry.name || state.current?.mine_name || state.current?.name || '资料坐标',
    location: state.current?.location,
    area: state.current?.area,
    coordinateSystem: geometry.coordinate_system || '',
    coordinateFormat: geometry.coordinate_format || '',
    conversionStatus: geometry.conversion_status || '',
    text: geometry.raw_coordinates || '',
    normalizedCoordinates: geometry.normalized_coordinates,
  })).filter((source) => normalizedGeometryPoints(source.normalizedCoordinates).length);
  if (geometrySources.length) return geometrySources;

  const noticeSources = state.notices.map((notice) => {
    const coordMatch = (notice.raw_text || '').match(/(?:区域坐标|拐点坐标|坐标)[\s\S]{0,1200}/);
    return {
      id: notice.id,
      sourceType: '公告',
      name: notice.mine_name || notice.mining_right_name || notice.title || '公告坐标',
      location: notice.location,
      area: notice.area,
      coordinateSystem: '',
      text: notice.coordinates || coordMatch?.[0] || '',
    };
  });
  const fieldSources = state.fields
    .filter((field) => field.field_key === 'coordinates' || /拐点坐标|矿区范围|范围坐标/.test(field.field_label || ''))
    .map((field) => ({
      id: field.id,
      sourceType: '资料',
      name: state.current?.mine_name || state.current?.name || field.field_label || '资料坐标',
      location: state.current?.location,
      area: state.current?.area,
      coordinateSystem: state.fields.find((item) => item.field_key === 'coordinate_system')?.final_value || '',
      text: field.final_value || field.user_value || field.ai_value || '',
    }));
  const documentSources = state.documentCoordinates.slice(0, 1).map((item) => ({
    id: item.id,
    sourceType: '资料',
    name: item.title || item.file_name || '资料坐标',
    location: state.current?.location,
    area: state.current?.area,
    coordinateSystem: item.coordinate_system || '',
    text: item.raw_coordinates || '',
  }));
  const seen = new Set();
  return [...geometrySources, ...noticeSources, ...fieldSources, ...documentSources].filter((source) => {
    const text = String(source.text || '').trim();
    const normalizedPoints = normalizedGeometryPoints(source.normalizedCoordinates);
    const pointKey = normalizedPoints.map((point) => `${point.lon.toFixed(8)},${point.lat.toFixed(8)}`).join('|');
    const key = pointKey || text.replace(/\s+/g, '').slice(0, 300);
    if ((!text && !pointKey) || seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function mapFeatures() {
  return mapCoordinateSources().map((source) => ({
    ...source,
    points: normalizedGeometryPoints(source.normalizedCoordinates).length
      ? normalizedGeometryPoints(source.normalizedCoordinates)
      : parseCoordinateText(source.text, source.coordinateSystem),
  })).filter((feature) => feature.points.length >= 1);
}

function lonLatToWorld(lon, lat, zoom) {
  const size = MAP_TILE_SIZE * (2 ** zoom);
  const safeLat = clamp(lat, -85, 85);
  const sin = Math.sin((safeLat * Math.PI) / 180);
  return {
    x: ((lon + 180) / 360) * size,
    y: (0.5 - Math.log((1 + sin) / (1 - sin)) / (4 * Math.PI)) * size,
  };
}

function normalizeLon(lon) {
  return ((((lon + 180) % 360) + 360) % 360) - 180;
}

function worldToLonLat(x, y, zoom) {
  const size = MAP_TILE_SIZE * (2 ** zoom);
  const lon = normalizeLon((x / size) * 360 - 180);
  const n = Math.PI - (2 * Math.PI * y) / size;
  const lat = (180 / Math.PI) * Math.atan(Math.sinh(n));
  return { lon, lat: clamp(lat, -85, 85) };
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
  let zoom = MAP_MIN_ZOOM;
  for (let candidate = 16; candidate >= MAP_MIN_ZOOM; candidate -= 1) {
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
  const provider = MAP_TILE_PROVIDERS[state.mapLayer] || MAP_TILE_PROVIDERS.street;
  const tileSize = MAP_TILE_SIZE;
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
      img.src = provider.url(view.zoom, wrappedX, y);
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
    name.textContent = feature.name || '矿区范围';
    svg.appendChild(name);
  });
}

function renderMapInfo(features, view) {
  const primary = features[0];
  const bounds = view.bounds;
  const totalPoints = features.reduce((sum, feature) => sum + feature.points.length, 0);
  const provider = MAP_TILE_PROVIDERS[state.mapLayer] || MAP_TILE_PROVIDERS.street;
  const sourceTypes = [...new Set(features.map((feature) => feature.sourceType).filter(Boolean))];
  const conversionLabel = {
    converted_to_wgs84: '已转换为 WGS84',
    already_wgs84: '原始经纬度',
    unconverted: '未完成转换',
  }[primary.conversionStatus] || '';
  $('#mapSummary').textContent = [
    `来源：${sourceTypes.join('、')}`,
    primary.coordinateSystem ? `坐标系：${primary.coordinateSystem}` : '',
    primary.coordinateFormat ? `格式：${primary.coordinateFormat}` : '',
    conversionLabel,
    primary.location ? `位置：${primary.location}` : '',
    primary.area ? `面积：${primary.area}` : '',
    `中心：${view.center.lon.toFixed(6)}, ${view.center.lat.toFixed(6)}`,
    `范围：${bounds.minLon.toFixed(6)}-${bounds.maxLon.toFixed(6)} / ${bounds.minLat.toFixed(6)}-${bounds.maxLat.toFixed(6)}`,
    `坐标点：${totalPoints} 个`,
  ].filter(Boolean).join('；');
  $('#mapPoints').innerHTML = `
    <div><span>来源</span><strong>${escapeHtml(`${primary.sourceType} · ${primary.name || '矿区范围'}`)}</strong></div>
  ${primary.points.map((point) => `
    <div><span>${escapeHtml(point.id)}</span><strong>${point.lon.toFixed(7)}, ${point.lat.toFixed(7)}${point.converted ? '（已转换）' : ''}</strong></div>
  `).join('')}`;
  $('#mapAttribution').textContent = provider.attribution;
}

function renderMapControls() {
  $$('.map-layer-btn').forEach((button) => {
    button.classList.toggle('active', button.dataset.mapLayer === state.mapLayer);
  });
}

function renderMapPanelState() {
  const panel = $('#mapPanel');
  const button = $('#mapPanelToggleBtn');
  if (!panel || !button) return;
  panel.classList.toggle('collapsed', state.mapPanelCollapsed);
  button.textContent = state.mapPanelCollapsed ? '展开' : '收起';
  button.setAttribute('aria-expanded', String(!state.mapPanelCollapsed));
}

function toggleMapPanel() {
  state.mapPanelCollapsed = !state.mapPanelCollapsed;
  renderMapPanelState();
}

function ensureMapView() {
  if (state.mapView) return true;
  renderMapSummary();
  return Boolean(state.mapView);
}

function setMapLayer(layer) {
  if (!MAP_TILE_PROVIDERS[layer]) return;
  state.mapLayer = layer;
  renderMapControls();
  if (ensureMapView()) renderMapSummary();
}

function zoomMap(delta, anchor = null) {
  if (!ensureMapView()) return;
  const view = state.mapView;
  const nextZoom = clamp(view.zoom + delta, MAP_MIN_ZOOM, MAP_MAX_ZOOM);
  if (nextZoom === view.zoom) return;

  let center = view.center;
  if (anchor) {
    const currentCenter = lonLatToWorld(view.center.lon, view.center.lat, view.zoom);
    const offset = { x: anchor.x - view.width / 2, y: anchor.y - view.height / 2 };
    const anchorLonLat = worldToLonLat(currentCenter.x + offset.x, currentCenter.y + offset.y, view.zoom);
    const nextAnchorWorld = lonLatToWorld(anchorLonLat.lon, anchorLonLat.lat, nextZoom);
    center = worldToLonLat(nextAnchorWorld.x - offset.x, nextAnchorWorld.y - offset.y, nextZoom);
  }

  state.mapView = { ...view, center, zoom: nextZoom };
  renderMapSummary();
}

function panMapBy(dx, dy) {
  if (!state.mapView) return;
  const view = state.mapView;
  const center = lonLatToWorld(view.center.lon, view.center.lat, view.zoom);
  state.mapView = {
    ...view,
    center: worldToLonLat(center.x - dx, center.y - dy, view.zoom),
  };
  renderMapSummary();
}

function renderMapSummary() {
  const shell = $('.map-shell');
  const features = mapFeatures();
  const coordinateSources = mapCoordinateSources();
  const tiles = $('#mapTiles');
  const overlay = $('#mapOverlay');
  if (!features.length || !shell) {
    $('#mapSummary').textContent = coordinateSources.length
      ? `已找到 ${coordinateSources.length} 处坐标文本，但暂未识别为可直接绘制的经纬度；请确认坐标系统，或转换为 WGS84/CGCS2000 经纬度。`
      : '暂无坐标数据';
    $('#mapPoints').innerHTML = '';
    $('#mapAttribution').textContent = (MAP_TILE_PROVIDERS[state.mapLayer] || MAP_TILE_PROVIDERS.street).attribution;
    if (tiles) tiles.innerHTML = '';
    if (overlay) overlay.textContent = '';
    renderMapControls();
    renderMapPanelState();
    return;
  }
  const width = Math.max(320, shell.clientWidth);
  const height = Math.max(360, shell.clientHeight);
  const view = state.mapView || mapViewForFeatures(features, width, height);
  state.mapView = { ...view, width, height };
  renderMapTiles(state.mapView);
  renderMapOverlay(features, state.mapView);
  renderMapInfo(features, state.mapView);
  renderMapControls();
  renderMapPanelState();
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
        <strong>${escapeHtml(report.title)}</strong>
        <p>${escapeHtml(report.generated_at)}</p>
      </div>
      <a class="primary-btn compact" href="/api/reports/${escapeHtml(report.id)}/download">下载</a>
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

function mapEventPoint(event) {
  const rect = $('.map-shell').getBoundingClientRect();
  return { x: event.clientX - rect.left, y: event.clientY - rect.top };
}

function mapEventHitsControl(event) {
  return Boolean(event.target.closest('.map-panel, .map-controls'));
}

function startMapDrag(event) {
  if (event.button !== 0 || mapEventHitsControl(event) || !ensureMapView()) return;
  state.mapDrag = {
    pointerId: event.pointerId,
    lastX: event.clientX,
    lastY: event.clientY,
  };
  const shell = $('.map-shell');
  shell.setPointerCapture(event.pointerId);
  shell.classList.add('is-dragging');
}

function moveMapDrag(event) {
  if (!state.mapDrag || state.mapDrag.pointerId !== event.pointerId) return;
  const dx = event.clientX - state.mapDrag.lastX;
  const dy = event.clientY - state.mapDrag.lastY;
  state.mapDrag.lastX = event.clientX;
  state.mapDrag.lastY = event.clientY;
  panMapBy(dx, dy);
}

function stopMapDrag(event) {
  if (!state.mapDrag || state.mapDrag.pointerId !== event.pointerId) return;
  state.mapDrag = null;
  $('.map-shell').classList.remove('is-dragging');
}

function handleMapWheel(event) {
  if (mapEventHitsControl(event)) return;
  event.preventDefault();
  const now = Date.now();
  if (now - state.mapLastWheelAt < 120) return;
  state.mapLastWheelAt = now;
  zoomMap(event.deltaY < 0 ? 1 : -1, mapEventPoint(event));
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
  $('#mapPanelToggleBtn').addEventListener('click', toggleMapPanel);
  $('#mapZoomInBtn').addEventListener('click', () => zoomMap(1));
  $('#mapZoomOutBtn').addEventListener('click', () => zoomMap(-1));
  $('.map-shell').addEventListener('pointerdown', startMapDrag);
  $('.map-shell').addEventListener('pointermove', moveMapDrag);
  $('.map-shell').addEventListener('pointerup', stopMapDrag);
  $('.map-shell').addEventListener('pointercancel', stopMapDrag);
  $('.map-shell').addEventListener('wheel', handleMapWheel, { passive: false });
  $$('.map-layer-btn').forEach((button) => {
    button.addEventListener('click', () => setMapLayer(button.dataset.mapLayer));
  });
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
