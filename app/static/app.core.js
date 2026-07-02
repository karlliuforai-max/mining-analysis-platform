const state = {
  projects: [],
  current: null,
  files: [],
  fields: [],
  resources: [],
  explorationWorks: [],
  oreVeins: [],
  risks: [],
  notices: [],
  documentCoordinates: [],
  mapGeometries: [],
  reports: [],
  settings: null,
  activeTab: 'source',
  mapView: null,
  mapLayer: 'street',
  mapLabelsVisible: true,
  mapBoundariesVisible: false,
  mapTileOverlayOpacity: 100,
  mapMineOpacity: 100,
  mapMeasureMode: 'none',
  mapMeasurePoints: [],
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
const tiandituTileUrl = (tileSet, zoom, x, y) =>
  `/api/map-tiles/${tileSet}/${zoom}/${x}/${y}`;
const MAP_TILE_PROVIDERS = {
  street: {
    attribution: '底图 © OpenStreetMap contributors',
    url: (zoom, x, y) => `https://tile.openstreetmap.org/${zoom}/${x}/${y}.png`,
  },
  satellite: {
    attribution: '影像/注记 © 国家地理信息公共服务平台 天地图 GS(2024)0568号',
    maxZoom: 18,
    url: (zoom, x, y) => tiandituTileUrl('img_w', zoom, x, y),
    labelUrl: (zoom, x, y) => tiandituTileUrl('cia_w', zoom, x, y),
  },
  satelliteIntl: {
    attribution: '影像 © Esri, Maxar, Earthstar Geographics and the GIS User Community',
    url: (zoom, x, y) => `https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/${zoom}/${y}/${x}`,
  },
};
const MAP_BOUNDARY_TILE_URL = (zoom, x, y) => tiandituTileUrl('ibo_w', zoom, x, y);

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

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// 轮询后台任务直至完成/失败。后端的长耗时分析任务（DeepSeek）改为异步返回 job_id。
async function pollJob(jobId, { interval = 1500, timeout = 300000 } = {}) {
  const start = Date.now();
  for (;;) {
    await sleep(interval);
    const job = await api(`/api/jobs/${jobId}`);
    if (job.status === 'done') return job.result || {};
    if (job.status === 'failed') throw new Error(job.error || '任务执行失败');
    if (Date.now() - start > timeout) throw new Error('任务超时，请稍后在列表中查看结果');
  }
}

// 提交一个异步任务并等待其完成，返回任务结果。pollOptions 透传给 pollJob（如更长的 timeout）。
async function runJob(path, options = {}, pollOptions = {}) {
  const { job_id: jobId } = await api(path, { method: 'POST', ...options });
  return pollJob(jobId, pollOptions);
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

// 板块顺序与归属按开发文档 v0.0.7 第 6.2 节调整。
// 坐标相关字段（coordinates / coordinate_system）单独以坐标表格呈现，矿种/资源量摘要
// 详情已在资源量板块展示，均不在通用字段分组里渲染（见 ANALYSIS_FIELD_HIDDEN）。
const FIELD_GROUPS = [
  { title: '矿权相关', keys: ['mine_name', 'right_type', 'right_no', 'valid_until'] },
  { title: '位置/范围', keys: ['location', 'area', 'mining_elevation'] },
  { title: '矿山条件', keys: ['exploration_level', 'mining_method', 'production_scale', 'service_life', 'recoverable_reserve'] },
  { title: '矿石品质', keys: ['average_grade', 'hardness', 'main_elements'] },
  { title: '选矿工艺', keys: ['processing_method'] },
  { title: '水工环条件', keys: ['hydrogeology', 'engineering_geology', 'environmental_geology'] },
  { title: '编制相关', keys: ['report_name', 'compiler', 'client', 'report_date'] },
];

// 这些字段不在通用字段分组里展示：坐标走独立坐标表，矿种/资源量摘要已在资源量板块。
const ANALYSIS_FIELD_HIDDEN = new Set(['coordinates', 'coordinate_system', 'mineral_type', 'resource_summary']);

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
