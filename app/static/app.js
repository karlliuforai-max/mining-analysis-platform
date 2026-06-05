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
};

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));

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
  toast(result.error ? `解析失败：${result.error}` : `解析完成：${result.pages} 页`);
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
  renderNotices();
  renderMapSummary();
}

function renderNotices() {
  $('#noticeList').innerHTML = state.notices.map((notice) => `
    <article class="notice-item">
      <header>
        <div>
          <strong>${compact(notice.title)}</strong>
          <p>${compact(notice.notice_type)} · ${compact(notice.publish_date)} · ${compact(notice.source_site)}</p>
        </div>
        <span class="status-badge">${compact(notice.is_clean_transfer)}</span>
      </header>
      <p>矿山：${compact(notice.mine_name || notice.mining_right_name)}；矿种：${compact(notice.mineral_type)}；起始价：${compact(notice.starting_price)}；保证金：${compact(notice.deposit_amount)}</p>
      <p>${compact(notice.risk_summary, '暂无公告风险摘要')}</p>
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

function updateCreateButton() {
  $('#createProjectBtn').disabled = !$('#newProjectName').value.trim();
}

async function loadSettings() {
  state.settings = await api('/api/settings');
  $('#deepseekBaseUrl').value = state.settings.deepseek_base_url || 'https://api.deepseek.com';
  $('#deepseekModel').value = state.settings.deepseek_model || 'deepseek-v4-flash';
  $('#deepseekApiKey').value = '';
  $('#deepseekKeyStatus').textContent = state.settings.deepseek_api_key_configured
    ? 'API Key 已配置。留空保存时不会覆盖现有 Key。'
    : 'API Key 未配置。运行分析前请填写 DeepSeek API Key。';
}

async function openSettings() {
  await loadSettings();
  $('#settingsDialog').showModal();
}

async function saveSettings(event) {
  event.preventDefault();
  const payload = {
    deepseek_base_url: $('#deepseekBaseUrl').value.trim() || 'https://api.deepseek.com',
    deepseek_model: $('#deepseekModel').value,
  };
  const key = $('#deepseekApiKey').value.trim();
  if (key) payload.deepseek_api_key = key;
  state.settings = await api('/api/settings', { method: 'POST', body: JSON.stringify(payload) });
  $('#settingsDialog').close();
  toast('DeepSeek 设置已保存');
}

function renderMapSummary() {
  const notice = state.notices.find((item) => item.location || item.area || item.raw_text);
  if (!notice) {
    $('#mapSummary').textContent = '暂无坐标数据';
    return;
  }
  const coordMatch = (notice.raw_text || '').match(/拐点(?:编号|坐标)?[\s\S]{0,260}/);
  $('#mapSummary').textContent = [
    notice.location ? `位置：${notice.location}` : '',
    notice.area ? `面积：${notice.area}` : '',
    coordMatch ? coordMatch[0].replace(/\s+/g, ' ') : '坐标表待解析',
  ].filter(Boolean).join('；');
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
  $('#saveProjectBtn').addEventListener('click', saveProject);
  $('#deleteProjectBtn').addEventListener('click', () => runAction(deleteCurrentProject));
  $('#refreshBtn').addEventListener('click', () => loadProjects());
  $('#projectSearch').addEventListener('input', renderProjectList);
  $('#uploadForm').addEventListener('submit', (event) => runAction(() => uploadFiles(event)));
  $('#runAnalysisBtn').addEventListener('click', () => runAction(runAnalysis));
  $('#noticeForm').addEventListener('submit', (event) => runAction(() => fetchNotice(event)));
  $('#generateReportBtn').addEventListener('click', () => runAction(generateReport));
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
