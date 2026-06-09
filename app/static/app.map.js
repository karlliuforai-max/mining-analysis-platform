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
  if (/北京\s*54|1954|北京坐标/.test(coordinateSystem)) return { a: 6378245, f: 1 / 298.3 };
  if (/西安\s*80|1980|西安坐标/.test(coordinateSystem)) return { a: 6378140, f: 1 / 298.257 };
  return { a: 6378137, f: 1 / 298.257222101 };
}

function centralMeridianForZone(zone, coordinateSystem = '') {
  if (zone <= 23 || /北京\s*54|1954|北京坐标/.test(coordinateSystem)) return zone * 6 - 3;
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

function parseExplicitNumberedPairs(text, coordinateSystem = '') {
  const points = [];
  const pattern = /(?<!\d)(\d{1,3})\s*[:：]\s*(-?\d+(?:\.\d+)?)\s*[,，\s]+(-?\d+(?:\.\d+)?)/g;
  String(text).replace(pattern, (match, id, first, second) => {
    const point = pointFromNumberTriple(Number(id), Number(first), Number(second), coordinateSystem || text);
    if (point) addUniquePoint(points, point);
    return match;
  });
  return points.sort((left, right) => Number(left.id) - Number(right.id));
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
  const explicitPoints = parseExplicitNumberedPairs(rawText, coordinateSystem);
  if (explicitPoints.length >= 2) return explicitPoints;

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

async function analyzeCoordinates() {
  if (!state.current) return;
  const prompt = $('#coordinatePrompt') ? $('#coordinatePrompt').value.trim() : '';
  toast('正在单独调用 DeepSeek 分析坐标...', { sticky: true });
  const result = await runJob(`/api/projects/${state.current.id}/coordinates/analyze`, {
    body: JSON.stringify({ prompt }),
  });
  toast(`坐标分析完成：坐标组 ${result.geometries || 0}，点 ${result.points || 0}`);
  await Promise.all([loadFields(), loadMapGeometries()]);
  state.mapView = null;
  renderMapSummary();
}
