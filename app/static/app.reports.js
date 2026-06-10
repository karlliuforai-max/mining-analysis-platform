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
      <div class="report-actions">
        <a class="primary-btn compact" href="/api/reports/${escapeHtml(report.id)}/download">下载</a>
        <button class="danger-btn compact" type="button" data-delete-report="${escapeHtml(report.id)}">删除</button>
      </div>
    </article>
  `).join('') || '<p class="muted">暂无报告</p>';
}

async function deleteReport(reportId) {
  if (!confirm('确定删除这份已生成报告？')) return;
  await api(`/api/reports/${reportId}`, { method: 'DELETE' });
  toast('报告已删除');
  await loadReports();
}

async function generateReport() {
  if (!state.current) return;
  const mapSnapshot = await captureMapSnapshot();
  const report = await api(`/api/projects/${state.current.id}/reports/summary`, {
    method: 'POST',
    body: JSON.stringify({ map_snapshot: mapSnapshot }),
  });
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
  if (state.mapMeasureMode !== 'none') {
    addMapMeasurePoint(mapEventPoint(event));
    return;
  }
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
