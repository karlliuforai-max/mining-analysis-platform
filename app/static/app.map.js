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

  // 公告坐标优先使用结构化的 notice.coordinates；公告原文(raw_text)不在列表响应里，
  // 其坐标已由后端在抓取时生成 map_geometries（上面的 geometrySources 优先）。
  const noticeSources = state.notices.map((notice) => ({
    id: notice.id,
    sourceType: '公告',
    name: notice.mine_name || notice.mining_right_name || notice.title || '公告坐标',
    location: notice.location,
    area: notice.area,
    coordinateSystem: '',
    text: notice.coordinates || '',
  }));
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

function screenToLonLat(point, view) {
  const center = lonLatToWorld(view.center.lon, view.center.lat, view.zoom);
  return worldToLonLat(
    center.x + point.x - view.width / 2,
    center.y + point.y - view.height / 2,
    view.zoom,
  );
}

function haversineDistance(left, right) {
  const radius = 6371008.8;
  const lat1 = (left.lat * Math.PI) / 180;
  const lat2 = (right.lat * Math.PI) / 180;
  const dLat = ((right.lat - left.lat) * Math.PI) / 180;
  const dLon = ((right.lon - left.lon) * Math.PI) / 180;
  const a = Math.sin(dLat / 2) ** 2
    + Math.cos(lat1) * Math.cos(lat2) * Math.sin(dLon / 2) ** 2;
  return 2 * radius * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}

function measureDistance(points) {
  return points.slice(1).reduce((sum, point, index) => sum + haversineDistance(points[index], point), 0);
}

function measureArea(points) {
  if (points.length < 3) return 0;
  const radius = 6371008.8;
  const centerLat = points.reduce((sum, point) => sum + point.lat, 0) / points.length;
  const latScale = (Math.PI / 180) * radius;
  const lonScale = latScale * Math.cos((centerLat * Math.PI) / 180);
  const projected = points.map((point) => ({ x: point.lon * lonScale, y: point.lat * latScale }));
  const area = projected.reduce((sum, point, index) => {
    const next = projected[(index + 1) % projected.length];
    return sum + point.x * next.y - next.x * point.y;
  }, 0);
  return Math.abs(area) / 2;
}

function formatDistance(meters) {
  if (meters >= 1000) return `${(meters / 1000).toFixed(2)} km`;
  return `${Math.round(meters)} m`;
}

function formatArea(squareMeters) {
  if (!squareMeters) return '0 m²';
  const hectares = squareMeters / 10000;
  const mu = squareMeters / 666.6667;
  if (squareMeters >= 10000) return `${hectares.toFixed(2)} 公顷 / ${mu.toFixed(1)} 亩`;
  return `${Math.round(squareMeters)} m² / ${mu.toFixed(1)} 亩`;
}

function currentMeasureResult() {
  const points = state.mapMeasurePoints;
  if (state.mapMeasureMode === 'distance') {
    return points.length >= 2 ? `距离 ${formatDistance(measureDistance(points))}` : '测距：0 m';
  }
  if (state.mapMeasureMode === 'area') {
    return points.length >= 3 ? `面积 ${formatArea(measureArea(points))}` : '测面：0 m²';
  }
  if (points.length >= 3) return `面积 ${formatArea(measureArea(points))}`;
  if (points.length >= 2) return `距离 ${formatDistance(measureDistance(points))}`;
  return '未测量';
}

function renderMapMeasurement(view = state.mapView) {
  const svg = $('#mapMeasureOverlay');
  const readout = $('#mapMeasureReadout');
  if (readout) readout.textContent = currentMeasureResult();
  if (!svg) return;
  svg.textContent = '';
  if (!view) return;
  svg.setAttribute('viewBox', `0 0 ${view.width} ${view.height}`);
  const points = state.mapMeasurePoints.map((point) => ({ ...point, ...pointToScreen(point, view) }));
  if (!points.length) return;
  const ns = 'http://www.w3.org/2000/svg';
  const pathPoints = points.map((point) => `${point.x},${point.y}`).join(' ');
  if (state.mapMeasureMode === 'area' && points.length >= 3) {
    const polygon = document.createElementNS(ns, 'polygon');
    polygon.setAttribute('points', pathPoints);
    polygon.setAttribute('class', 'measure-polygon');
    svg.appendChild(polygon);
  }
  if (points.length >= 2) {
    const line = document.createElementNS(ns, 'polyline');
    line.setAttribute('points', pathPoints);
    line.setAttribute('class', 'measure-line');
    svg.appendChild(line);
  }
  points.forEach((point, index) => {
    const circle = document.createElementNS(ns, 'circle');
    circle.setAttribute('cx', point.x);
    circle.setAttribute('cy', point.y);
    circle.setAttribute('r', '4');
    circle.setAttribute('class', 'measure-point');
    svg.appendChild(circle);
    const label = document.createElementNS(ns, 'text');
    label.setAttribute('x', point.x + 7);
    label.setAttribute('y', point.y - 7);
    label.setAttribute('class', 'measure-label');
    label.textContent = String(index + 1);
    svg.appendChild(label);
  });
  if (points.length >= 2) {
    const last = points[points.length - 1];
    const result = document.createElementNS(ns, 'text');
    result.setAttribute('x', last.x + 10);
    result.setAttribute('y', last.y + 18);
    result.setAttribute('class', 'measure-result-label');
    result.textContent = currentMeasureResult();
    svg.appendChild(result);
  }
}

function setMapMeasureMode(mode) {
  state.mapMeasureMode = state.mapMeasureMode === mode ? 'none' : mode;
  state.mapMeasurePoints = [];
  renderMapControls();
  renderMapMeasurement();
}

function clearMapMeasurement() {
  state.mapMeasurePoints = [];
  renderMapMeasurement();
}

function addMapMeasurePoint(screenPoint) {
  if (!state.mapView || state.mapMeasureMode === 'none') return;
  state.mapMeasurePoints.push(screenToLonLat(screenPoint, state.mapView));
  renderMapMeasurement(state.mapView);
}

function setMapOverlayToggle(key) {
  if (key === 'labels') state.mapLabelsVisible = !state.mapLabelsVisible;
  if (key === 'boundaries') state.mapBoundariesVisible = !state.mapBoundariesVisible;
  renderMapControls();
  if (ensureMapView()) renderMapSummary();
}

function setMapOpacity(kind, value) {
  const opacity = clamp(Number(value) || 100, 0, 100);
  if (kind === 'mine') state.mapMineOpacity = opacity;
  if (kind === 'tileOverlay') state.mapTileOverlayOpacity = opacity;
  renderMapControls();
  if (ensureMapView()) renderMapSummary();
}

function createMapTileImage(src, left, top, className = 'map-base-tile') {
  const img = document.createElement('img');
  img.alt = '';
  img.loading = 'lazy';
  img.referrerPolicy = 'no-referrer';
  img.className = className;
  img.src = src;
  img.style.left = `${left}px`;
  img.style.top = `${top}px`;
  if (className !== 'map-base-tile') {
    img.style.opacity = String(state.mapTileOverlayOpacity / 100);
  }
  return img;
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
      const left = Math.round(x * tileSize - topLeft.x);
      const top = Math.round(y * tileSize - topLeft.y);
      layer.appendChild(createMapTileImage(provider.url(view.zoom, wrappedX, y), left, top));
      if (state.mapLabelsVisible && provider.labelUrl) {
        layer.appendChild(createMapTileImage(provider.labelUrl(view.zoom, wrappedX, y), left, top, 'map-label-tile'));
      }
      if (state.mapBoundariesVisible) {
        layer.appendChild(createMapTileImage(MAP_BOUNDARY_TILE_URL(view.zoom, wrappedX, y), left, top, 'map-boundary-tile'));
      }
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
      polygon.setAttribute('fill-opacity', String(state.mapMineOpacity / 100));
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
  const labelsButton = $('#mapLabelsBtn');
  const boundariesButton = $('#mapBoundariesBtn');
  if (labelsButton) labelsButton.classList.toggle('active', state.mapLabelsVisible);
  if (boundariesButton) boundariesButton.classList.toggle('active', state.mapBoundariesVisible);
  $$('[data-measure-mode]').forEach((button) => {
    button.classList.toggle('active', button.dataset.measureMode === state.mapMeasureMode);
  });
  const mineOpacity = $('#mapMineOpacity');
  const tileOverlayOpacity = $('#mapTileOverlayOpacity');
  if (mineOpacity) mineOpacity.value = String(state.mapMineOpacity);
  if (tileOverlayOpacity) tileOverlayOpacity.value = String(state.mapTileOverlayOpacity);
  const shell = $('.map-shell');
  if (shell) shell.classList.toggle('is-measuring', state.mapMeasureMode !== 'none');
  renderMapMeasurement();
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
  const provider = MAP_TILE_PROVIDERS[state.mapLayer] || MAP_TILE_PROVIDERS.street;
  if (state.mapView) {
    state.mapView = {
      ...state.mapView,
      zoom: clamp(state.mapView.zoom, MAP_MIN_ZOOM, provider.maxZoom ?? MAP_MAX_ZOOM),
    };
  }
  renderMapControls();
  if (ensureMapView()) renderMapSummary();
}

function zoomMap(delta, anchor = null) {
  if (!ensureMapView()) return;
  const view = state.mapView;
  const provider = MAP_TILE_PROVIDERS[state.mapLayer] || MAP_TILE_PROVIDERS.street;
  const nextZoom = clamp(view.zoom + delta, MAP_MIN_ZOOM, provider.maxZoom ?? MAP_MAX_ZOOM);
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
  const measureOverlay = $('#mapMeasureOverlay');
  if (!features.length || !shell) {
    $('#mapSummary').textContent = coordinateSources.length
      ? `已找到 ${coordinateSources.length} 处坐标文本，但暂未识别为可直接绘制的经纬度；请确认坐标系统，或转换为 WGS84/CGCS2000 经纬度。`
      : '暂无坐标数据';
    $('#mapPoints').innerHTML = '';
    $('#mapAttribution').textContent = (MAP_TILE_PROVIDERS[state.mapLayer] || MAP_TILE_PROVIDERS.street).attribution;
    if (tiles) tiles.innerHTML = '';
    if (overlay) overlay.textContent = '';
    if (measureOverlay) measureOverlay.textContent = '';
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
  renderMapMeasurement(state.mapView);
  renderMapInfo(features, state.mapView);
  renderMapControls();
  renderMapPanelState();
}

function fitMapToData() {
  state.mapView = null;
  renderMapSummary();
}

function waitForMapTileImages(timeout = 1800) {
  const images = $$('#mapTiles img');
  return Promise.all(images.map((img) => {
    if (img.complete) return Promise.resolve();
    return new Promise((resolve) => {
      const done = () => resolve();
      const timer = window.setTimeout(done, timeout);
      img.addEventListener('load', () => {
        window.clearTimeout(timer);
        done();
      }, { once: true });
      img.addEventListener('error', () => {
        window.clearTimeout(timer);
        done();
      }, { once: true });
    });
  }));
}

function canvasPoint(point, view) {
  return pointToScreen(point, view);
}

function drawMapFeaturesToCanvas(ctx, view) {
  // 配色与 style.css 中 .mine-polygon / .mine-polygon-1/-2/-3 保持一致。
  const colors = [
    { fill: `rgba(217, 119, 87, ${0.25 * state.mapMineOpacity / 100})`, stroke: '#bd5d3a' },
    { fill: `rgba(120, 140, 93, ${0.25 * state.mapMineOpacity / 100})`, stroke: '#66794c' },
    { fill: `rgba(106, 155, 204, ${0.25 * state.mapMineOpacity / 100})`, stroke: '#4a7cab' },
    { fill: `rgba(191, 77, 67, ${0.22 * state.mapMineOpacity / 100})`, stroke: '#a83a31' },
  ];
  ctx.save();
  mapFeatures().forEach((feature, index) => {
    const projected = feature.points.map((point) => ({ ...point, ...canvasPoint(point, view) }));
    const color = colors[index % colors.length];
    if (projected.length >= 3) {
      ctx.beginPath();
      projected.forEach((point, pointIndex) => {
        if (pointIndex === 0) ctx.moveTo(point.x, point.y);
        else ctx.lineTo(point.x, point.y);
      });
      ctx.closePath();
      ctx.fillStyle = color.fill;
      ctx.strokeStyle = color.stroke;
      ctx.lineWidth = 3;
      ctx.fill();
      ctx.stroke();
    }
    projected.forEach((point) => {
      ctx.beginPath();
      ctx.arc(point.x, point.y, 5, 0, Math.PI * 2);
      ctx.fillStyle = '#fff';
      ctx.strokeStyle = '#262624';
      ctx.lineWidth = 2;
      ctx.fill();
      ctx.stroke();
      ctx.font = '800 12px Arial, sans-serif';
      ctx.lineWidth = 4;
      ctx.strokeStyle = '#fff';
      ctx.fillStyle = '#262624';
      ctx.strokeText(point.id, point.x + 7, point.y - 7);
      ctx.fillText(point.id, point.x + 7, point.y - 7);
    });
    if (projected.length) {
      const center = projected.reduce((sum, point) => ({ x: sum.x + point.x, y: sum.y + point.y }), { x: 0, y: 0 });
      center.x /= projected.length;
      center.y /= projected.length;
      ctx.font = '800 13px Arial, sans-serif';
      ctx.textAlign = 'center';
      ctx.lineWidth = 5;
      ctx.strokeStyle = '#fff';
      ctx.fillStyle = '#262624';
      ctx.strokeText(feature.name || '矿区范围', center.x, center.y);
      ctx.fillText(feature.name || '矿区范围', center.x, center.y);
      ctx.textAlign = 'left';
    }
  });
  ctx.restore();
}

function drawMeasurementToCanvas(ctx, view) {
  const points = state.mapMeasurePoints.map((point) => ({ ...point, ...canvasPoint(point, view) }));
  if (!points.length) return;
  ctx.save();
  if (state.mapMeasureMode === 'area' && points.length >= 3) {
    ctx.beginPath();
    points.forEach((point, index) => {
      if (index === 0) ctx.moveTo(point.x, point.y);
      else ctx.lineTo(point.x, point.y);
    });
    ctx.closePath();
    ctx.fillStyle = 'rgba(225, 29, 72, 0.14)';
    ctx.strokeStyle = '#e11d48';
    ctx.lineWidth = 3;
    ctx.fill();
    ctx.stroke();
  }
  if (points.length >= 2) {
    ctx.beginPath();
    points.forEach((point, index) => {
      if (index === 0) ctx.moveTo(point.x, point.y);
      else ctx.lineTo(point.x, point.y);
    });
    ctx.strokeStyle = '#e11d48';
    ctx.lineWidth = 3;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.stroke();
  }
  points.forEach((point, index) => {
    ctx.beginPath();
    ctx.arc(point.x, point.y, 4, 0, Math.PI * 2);
    ctx.fillStyle = '#fff';
    ctx.strokeStyle = '#e11d48';
    ctx.lineWidth = 2;
    ctx.fill();
    ctx.stroke();
    ctx.font = '800 12px Arial, sans-serif';
    ctx.lineWidth = 4;
    ctx.strokeStyle = '#fff';
    ctx.fillStyle = '#881337';
    ctx.strokeText(String(index + 1), point.x + 7, point.y - 7);
    ctx.fillText(String(index + 1), point.x + 7, point.y - 7);
  });
  if (points.length >= 2) {
    const last = points[points.length - 1];
    ctx.font = '800 13px Arial, sans-serif';
    ctx.lineWidth = 4;
    ctx.strokeStyle = '#fff';
    ctx.fillStyle = '#881337';
    ctx.strokeText(currentMeasureResult(), last.x + 10, last.y + 18);
    ctx.fillText(currentMeasureResult(), last.x + 10, last.y + 18);
  }
  ctx.restore();
}

async function captureMapSnapshot() {
  if (!state.current) return null;
  const originalTab = state.activeTab;
  const restoreTab = () => {
    if (originalTab !== state.activeTab) switchTab(originalTab);
  };
  if (state.activeTab !== 'map') {
    switchTab('map');
    await new Promise((resolve) => window.requestAnimationFrame(() => window.requestAnimationFrame(resolve)));
  } else if (!ensureMapView()) {
    return null;
  }
  await waitForMapTileImages();
  const view = state.mapView;
  const shell = $('.map-shell');
  if (!view || !shell) {
    restoreTab();
    return null;
  }
  const exportScale = Math.min(1, 1200 / view.width);
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(1, Math.round(view.width * exportScale));
  canvas.height = Math.max(1, Math.round(view.height * exportScale));
  const ctx = canvas.getContext('2d');
  if (!ctx) {
    restoreTab();
    return null;
  }
  ctx.scale(exportScale, exportScale);
  ctx.fillStyle = '#e5e3d9';
  ctx.fillRect(0, 0, view.width, view.height);
  $$('#mapTiles img').forEach((img) => {
    if (!img.complete || !img.naturalWidth) return;
    const left = parseFloat(img.style.left || '0');
    const top = parseFloat(img.style.top || '0');
    ctx.globalAlpha = Number(img.style.opacity || 1);
    ctx.drawImage(img, left, top, MAP_TILE_SIZE, MAP_TILE_SIZE);
  });
  ctx.globalAlpha = 1;
  drawMapFeaturesToCanvas(ctx, view);
  drawMeasurementToCanvas(ctx, view);
  const provider = MAP_TILE_PROVIDERS[state.mapLayer] || MAP_TILE_PROVIDERS.street;
  ctx.font = '11px Arial, sans-serif';
  ctx.fillStyle = 'rgba(255, 255, 255, 0.88)';
  const attribution = provider.attribution;
  const textWidth = ctx.measureText(attribution).width + 16;
  ctx.fillRect(10, view.height - 28, Math.min(textWidth, view.width - 20), 20);
  ctx.fillStyle = '#57544d';
  ctx.fillText(attribution, 18, view.height - 14);
  let dataUrl = '';
  try {
    dataUrl = canvas.toDataURL('image/jpeg', 0.9);
  } catch {
    dataUrl = '';
  }
  restoreTab();
  if (!dataUrl) return null;
  const layerLabel = $('.map-layer-btn.active')?.textContent?.trim() || state.mapLayer;
  return {
    data_url: dataUrl,
    layer: layerLabel,
    center: `${view.center.lon.toFixed(6)}, ${view.center.lat.toFixed(6)}`,
    attribution,
  };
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
