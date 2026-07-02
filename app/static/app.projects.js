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

const TRASH_ICON = `<svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true" focusable="false">
  <path fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"
    d="M4 7h16M9 7V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2m2 0v12a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V7m4 4v6m4-6v6"/>
</svg>`;

function renderProjectList() {
  const keyword = $('#projectSearch').value.trim().toLowerCase();
  const list = $('#projectList');
  const projects = state.projects.filter((project) => {
    const haystack = [project.name, project.mine_name, project.mineral_type, project.location].join(' ').toLowerCase();
    return !keyword || haystack.includes(keyword);
  });
  // 拖动排序对应未过滤的完整列表，搜索过滤态下禁用拖动以免顺序错乱。
  const draggable = !keyword;
  list.innerHTML = projects.map((project) => `
    <div class="project-item ${state.current?.id === project.id ? 'active' : ''}" data-project-id="${escapeHtml(project.id)}"
      role="button" tabindex="0" ${draggable ? 'draggable="true"' : ''}>
      <button class="project-delete" type="button" data-delete-project="${escapeHtml(project.id)}" title="删除项目" aria-label="删除项目">${TRASH_ICON}</button>
      <strong>${escapeHtml(compact(project.name))}</strong>
      <span>${escapeHtml(compact(project.mineral_type))} · ${escapeHtml(compact(project.risk_level, '未评估'))}风险</span>
      <span>${escapeHtml(compact(project.location))}</span>
    </div>
  `).join('') || '<p class="muted">暂无项目</p>';
}

// HTML5 拖放排序：基于完整 state.projects 计算新顺序并持久化到后端。
let projectDragId = null;

function clearProjectDragMarks() {
  $$('.project-item').forEach((node) => node.classList.remove('dragging', 'drag-over'));
}

function onProjectDragStart(event) {
  const item = event.target.closest('.project-item[draggable="true"]');
  if (!item) return;
  projectDragId = item.dataset.projectId;
  event.dataTransfer.effectAllowed = 'move';
  item.classList.add('dragging');
}

function onProjectDragOver(event) {
  if (!projectDragId) return;
  const item = event.target.closest('.project-item');
  if (!item || item.dataset.projectId === projectDragId) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = 'move';
  $$('.project-item').forEach((node) => node.classList.toggle('drag-over', node === item));
}

function onProjectDrop(event) {
  if (!projectDragId) return;
  event.preventDefault();
  const target = event.target.closest('.project-item');
  const sourceId = projectDragId;
  projectDragId = null;
  clearProjectDragMarks();
  if (!target || target.dataset.projectId === sourceId) return;
  reorderProjects(sourceId, target.dataset.projectId);
}

function onProjectDragEnd() {
  projectDragId = null;
  clearProjectDragMarks();
}

async function reorderProjects(sourceId, targetId) {
  const list = state.projects;
  const from = list.findIndex((project) => project.id === sourceId);
  const to = list.findIndex((project) => project.id === targetId);
  if (from < 0 || to < 0) return;
  const [moved] = list.splice(from, 1);
  list.splice(to, 0, moved);
  renderProjectList();
  try {
    await api('/api/projects/reorder', { method: 'POST', body: JSON.stringify({ order: list.map((project) => project.id) }) });
  } catch (error) {
    toast('排序保存失败，刷新后将恢复');
  }
}

async function selectProject(projectId) {
  state.current = await api(`/api/projects/${projectId}`);
  state.files = [];
  state.fields = [];
  state.resources = [];
  state.explorationWorks = [];
  state.oreVeins = [];
  state.risks = [];
  state.notices = [];
  state.documentCoordinates = [];
  state.mapGeometries = [];
  state.reports = [];
  state.mapView = null;
  renderCurrent();
  await Promise.all([loadFiles(), loadFields(), loadResources(), loadExplorationWorks(), loadOreVeins(), loadRisks(), loadNotices(), loadDocumentCoordinates(), loadMapGeometries(), loadReports()]);
  if (state.activeTab === 'map') renderMapSummary();
}

function renderCurrent() {
  renderProjectList();
  if (!state.current?.id) {
    $('#emptyState').classList.remove('hidden');
    $('#projectPanel').classList.add('hidden');
    $('#currentTitle').textContent = '请选择或新建项目';
    $('#statusBadge').textContent = '未加载';
    return;
  }
  $('#emptyState').classList.add('hidden');
  $('#projectPanel').classList.remove('hidden');
  $('#currentTitle').textContent = state.current.name || '未命名项目';
  $('#statusBadge').textContent = compact(state.current.risk_level, '未评估');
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

async function deleteProject(projectId) {
  const project = state.projects.find((item) => item.id === projectId);
  const name = project?.name || '该项目';
  if (!confirm(`确定删除“${name}”？该项目的资料、公告分析和报告都会一起删除。`)) return;
  await api(`/api/projects/${projectId}`, { method: 'DELETE' });
  if (state.current?.id === projectId) {
    state.current = null;
    state.files = [];
    state.fields = [];
    state.resources = [];
    state.explorationWorks = [];
    state.oreVeins = [];
    state.risks = [];
    state.notices = [];
    state.documentCoordinates = [];
    state.mapGeometries = [];
    state.reports = [];
    renderCurrent();
  }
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
        <button class="ghost-btn compact" data-parse-file="${escapeHtml(file.id)}"${file.parse_status === '解析中' ? ' disabled' : ''}>解析</button>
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
  toast('解析中…（扫描件 OCR 可能需要几分钟）', { sticky: true });
  await loadFiles();  // 立即刷新，让「解析中」状态上屏
  try {
    // 扫描件 OCR 可能耗时数分钟，轮询超时放宽到 20 分钟。
    const result = await runJob(`/api/files/${fileId}/parse`, {}, { timeout: 1200000 });
    if (result.error) {
      toast(`解析失败：${result.error}`);
    } else {
      let msg = `解析完成：${result.pages} 页/块`;
      if (result.ocr_used) {
        const conf = result.avg_confidence != null ? `，平均置信度 ${result.avg_confidence}` : '';
        msg += `（OCR ${result.ocr_pages} 页${conf}）`;
      }
      if (result.note) msg += `；${result.note}`;
      toast(msg);
    }
  } catch (err) {
    toast(`解析失败：${err.message}`);
  }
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
  renderCoordinateBlock();
  if (state.activeTab === 'map') renderMapSummary();
}

function fieldValueByKey(key) {
  const field = state.fields.find((item) => item.field_key === key);
  return field ? (field.final_value || '') : '';
}

// 矿区拐点坐标 + 坐标系统单独以表格呈现，并提供一键复制，方便人工核对（文档 6.2）。
function renderCoordinateBlock() {
  const container = $('#coordinateBlock');
  if (!container) return;
  const system = fieldValueByKey('coordinate_system');
  const coordinates = fieldValueByKey('coordinates');
  if (!String(system).trim() && !String(coordinates).trim()) {
    container.innerHTML = '<p class="muted">暂无坐标数据</p>';
    return;
  }
  container.innerHTML = `
    <div class="coordinate-head">
      <span>坐标系统：<strong>${escapeHtml(compact(system))}</strong></span>
      <button class="ghost-btn compact" data-copy-coordinates="1">复制坐标</button>
    </div>
    <pre class="coordinate-text" id="coordinateText">${escapeHtml(coordinates || '')}</pre>
  `;
}

async function copyCoordinates() {
  const text = $('#coordinateText') ? $('#coordinateText').textContent : '';
  if (!text.trim()) {
    toast('暂无坐标可复制');
    return;
  }
  try {
    await navigator.clipboard.writeText(text);
    toast('坐标已复制到剪贴板');
  } catch {
    toast('复制失败，请手动选择文本复制');
  }
}

function renderFields() {
  const container = $('#fieldsGroups');
  const visibleFields = state.fields.filter((field) => !ANALYSIS_FIELD_HIDDEN.has(field.field_key));
  if (!visibleFields.length) {
    container.innerHTML = '<p class="muted">暂无分析字段</p>';
    return;
  }
  const groups = new Map();
  visibleFields.forEach((field) => {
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

function explorationCell(value) {
  const text = String(value ?? '').trim();
  if (!text || ['未填写', '未提取', '未知'].includes(text) || ['null', 'none', 'nan'].includes(text.toLowerCase())) return '-';
  return text;
}

function isCoreExplorationWork(item) {
  const text = [
    item.work_type,
    item.item_name,
    item.workload,
    item.distribution,
    item.note,
  ].filter(Boolean).join(' ');
  return /测绘|测量|地质填图|地形|剖面|钻探|钻孔|坑探|槽探|探槽|刻槽|浅井|探井|硐探|平硐/i.test(text);
}

async function loadExplorationWorks() {
  if (!state.current) return;
  const data = await api(`/api/projects/${state.current.id}/exploration-works`);
  state.explorationWorks = data.items || [];
  renderExplorationWorks();
}

function renderExplorationWorks() {
  const body = $('#explorationWorksTable');
  if (!body) return;
  const works = state.explorationWorks.filter(isCoreExplorationWork);
  body.innerHTML = works.map((item) => `
    <tr>
      <td>${escapeHtml(explorationCell(item.work_type))}</td>
      <td>${escapeHtml(explorationCell(item.item_name))}</td>
      <td>${escapeHtml(explorationCell(item.workload))}</td>
      <td>${escapeHtml(explorationCell(item.hole_count))}</td>
      <td>${escapeHtml(explorationCell(item.distribution))}</td>
      <td>${escapeHtml(explorationCell(item.note))}</td>
    </tr>
  `).join('') || '<tr><td colspan="6" class="muted">暂无核心探矿工程数据</td></tr>';
}

async function loadOreVeins() {
  if (!state.current) return;
  const data = await api(`/api/projects/${state.current.id}/ore-veins`);
  state.oreVeins = data.items || [];
  renderOreVeins();
}

function renderOreVeins() {
  const body = $('#oreVeinsTable');
  if (!body) return;
  body.innerHTML = state.oreVeins.map((item) => `
    <tr>
      <td>${escapeHtml(compact(item.vein_name))}</td>
      <td>${escapeHtml(compact(item.strike))}</td>
      <td>${escapeHtml(compact(item.dip))}</td>
      <td>${escapeHtml(compact(item.distribution))}</td>
      <td>${escapeHtml(compact(item.length))}</td>
      <td>${escapeHtml(compact(item.thickness))}</td>
      <td>${escapeHtml(compact(item.resource_amount))}</td>
      <td>${escapeHtml(compact(item.quality))}</td>
    </tr>
  `).join('') || '<tr><td colspan="8" class="muted">暂无矿脉/矿体数据</td></tr>';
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
    const result = await runJob(`/api/projects/${state.current.id}/analysis/geology`);
    toast(`DeepSeek 分析完成：字段 ${result.fields}，资源量 ${result.resources}，探矿 ${result.exploration_works || 0}，矿脉 ${result.ore_veins || 0}，风险 ${result.risks}，坐标 ${result.geometries || 0}`);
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
