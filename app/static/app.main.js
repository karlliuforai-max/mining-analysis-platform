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
  $('#refreshBtn').addEventListener('click', () => loadProjects());
  $('#projectSearch').addEventListener('input', renderProjectList);
  const projectListEl = $('#projectList');
  projectListEl.addEventListener('dragstart', onProjectDragStart);
  projectListEl.addEventListener('dragover', onProjectDragOver);
  projectListEl.addEventListener('drop', onProjectDrop);
  projectListEl.addEventListener('dragend', onProjectDragEnd);
  $('#uploadForm').addEventListener('submit', (event) => runAction(() => uploadFiles(event)));
  $('#runAnalysisBtn').addEventListener('click', () => runAction(runAnalysis));
  $('#noticeForm').addEventListener('submit', (event) => runAction(() => fetchNotice(event)));
  $('#generateReportBtn').addEventListener('click', () => runAction(generateReport));
  $('#fitMapBtn').addEventListener('click', fitMapToData);
  $('#analyzeCoordinatesBtn').addEventListener('click', () => runAction(analyzeCoordinates));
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
  $$('[data-map-toggle]').forEach((button) => {
    button.addEventListener('click', () => setMapOverlayToggle(button.dataset.mapToggle));
  });
  $$('[data-measure-mode]').forEach((button) => {
    button.addEventListener('click', () => setMapMeasureMode(button.dataset.measureMode));
  });
  $('[data-clear-measure]').addEventListener('click', clearMapMeasurement);
  $('#mapMineOpacity').addEventListener('input', (event) => setMapOpacity('mine', event.target.value));
  $('#mapTileOverlayOpacity').addEventListener('input', (event) => setMapOpacity('tileOverlay', event.target.value));
  window.addEventListener('resize', () => {
    if (state.activeTab === 'map') window.requestAnimationFrame(renderMapSummary);
  });
  $('#tabs').addEventListener('click', (event) => {
    const button = event.target.closest('[data-tab]');
    if (button) switchTab(button.dataset.tab);
  });
  document.body.addEventListener('click', (event) => runAction(async () => {
    const deleteProjectButton = event.target.closest('[data-delete-project]');
    if (deleteProjectButton) {
      await deleteProject(deleteProjectButton.dataset.deleteProject);
      return;
    }

    const projectButton = event.target.closest('[data-project-id]');
    if (projectButton) await selectProject(projectButton.dataset.projectId);

    const parseButton = event.target.closest('[data-parse-file]');
    if (parseButton) await parseFile(parseButton.dataset.parseFile);

    const deleteButton = event.target.closest('[data-delete-file]');
    if (deleteButton && confirm('确定删除这个文件？')) await deleteFile(deleteButton.dataset.deleteFile);

    const deleteReportButton = event.target.closest('[data-delete-report]');
    if (deleteReportButton) await deleteReport(deleteReportButton.dataset.deleteReport);

    const reanalyzeButton = event.target.closest('[data-reanalyze-notice]');
    if (reanalyzeButton) await reanalyzeNotice(reanalyzeButton.dataset.reanalyzeNotice);

    const saveButton = event.target.closest('[data-save-field]');
    if (saveButton) await saveField(saveButton.dataset.saveField);

    const ignoreButton = event.target.closest('[data-ignore-risk]');
    if (ignoreButton) await ignoreRisk(ignoreButton.dataset.ignoreRisk);

    const copyCoordButton = event.target.closest('[data-copy-coordinates]');
    if (copyCoordButton) await copyCoordinates();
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
