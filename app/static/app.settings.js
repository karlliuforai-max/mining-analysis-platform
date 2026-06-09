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

