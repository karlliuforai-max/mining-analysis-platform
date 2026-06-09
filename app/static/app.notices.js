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
  toast('正在抓取公告并调用 DeepSeek 分析', { sticky: true });
  await runJob(`/api/projects/${state.current.id}/auction-notices/fetch`, { body: JSON.stringify({ url }) });
  $('#noticeUrl').value = '';
  toast('公告已分析');
  await selectProject(state.current.id);
}

async function reanalyzeNotice(noticeId) {
  toast('正在重新分析公告', { sticky: true });
  await runJob(`/api/auction-notices/${noticeId}/analyze`);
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

