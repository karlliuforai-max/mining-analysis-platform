from __future__ import annotations

import math
import re
from typing import Any


def compact_space(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\u3000", " ")).strip()


def as_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace("，", ",")
    if not text:
        return None
    if re.fullmatch(r"-?\d{1,3}(?:,\d{3})+(?:\.\d+)?", text):
        text = text.replace(",", "")
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    if not match:
        return None
    try:
        return float(match.group(0))
    except ValueError:
        return None


def is_likely_lon_lat(lon: float, lat: float) -> bool:
    return -180 <= lon <= 180 and -85 <= lat <= 85


def is_likely_parsed_lon_lat(lon: float, lat: float) -> bool:
    return is_likely_lon_lat(lon, lat) and (abs(lon) > 10 or abs(lat) > 10)


def is_likely_projected_xy(northing: float, easting: float, coordinate_system: str = "") -> bool:
    if not (1_500_000 <= northing <= 6_000_000):
        return False
    if 10_000_000 <= easting <= 50_000_000:
        return True
    return bool(100_000 <= easting <= 900_000 and central_meridian_from_text(coordinate_system) is not None)


def is_projected_context(text: str = "") -> bool:
    text = str(text or "")
    if re.search(r"WGS\s*84|经纬度|经度|纬度|东经|北纬", text, re.I):
        return False
    return bool(re.search(r"CGCS|2000|西安|北京|1954|1980|高斯|克吕格|直角坐标|平面坐标|X\s*[（(]?m|Y\s*[（(]?m|拐点号\s*X\s*Y", text, re.I))


def infer_coordinate_system(*values: Any) -> str:
    text = " ".join(str(value or "") for value in values)
    if re.search(r"WGS\s*84|经纬度|经度|纬度|东经|北纬", text, re.I):
        return "WGS84 经纬度"
    if re.search(r"2000\s*国家大地坐标(?:系)?|CGCS\s*2000|国家\s*2000|2000\s*坐标", text, re.I):
        return "CGCS2000"
    if re.search(r"西安\s*80|1980\s*西安|西安坐标系", text, re.I):
        return "西安80"
    if re.search(r"北京\s*54|1954\s*北京|北京坐标系", text, re.I):
        return "北京54"
    return ""


def ellipsoid_for_coordinate_system(coordinate_system: str = "") -> tuple[float, float]:
    if re.search(r"北京\s*54|1954|北京坐标", coordinate_system):
        return 6_378_245.0, 1 / 298.3
    if re.search(r"西安\s*80|1980|西安坐标", coordinate_system):
        return 6_378_140.0, 1 / 298.257
    return 6_378_137.0, 1 / 298.257222101


def central_meridian_from_text(text: str = "") -> float | None:
    text = str(text or "")
    match = re.search(r"中央子午线\s*[:：]?\s*(\d{2,3}(?:\.\d+)?)", text)
    if match:
        return float(match.group(1))
    match = re.search(r"(?:带号|第)\s*(\d{2})\s*带", text)
    if match:
        return central_meridian_for_zone(int(match.group(1)), text)
    match = re.search(r"(\d{2})\s*带", text)
    if match and not re.search(r"\d\s*度带", text):
        return central_meridian_for_zone(int(match.group(1)), text)
    return None


def central_meridian_for_zone(zone: int, coordinate_system: str = "") -> float:
    if re.search(r"6\s*度带", coordinate_system) or zone <= 23 or re.search(r"北京\s*54|1954|北京坐标", coordinate_system):
        return zone * 6 - 3
    return zone * 3


def projected_to_lon_lat(northing: float, easting: float, coordinate_system: str = "") -> dict[str, float] | None:
    zone = int(math.floor(easting / 1_000_000)) if easting >= 1_000_000 else 0
    if 13 <= zone <= 45:
        false_easting = easting - zone * 1_000_000
        central_meridian = central_meridian_for_zone(zone, coordinate_system)
    else:
        central_meridian = central_meridian_from_text(coordinate_system)
        if central_meridian is None or not (100_000 <= easting <= 900_000):
            return None
        false_easting = easting

    easting_offset = false_easting - 500_000
    a, f = ellipsoid_for_coordinate_system(coordinate_system)
    e2 = f * (2 - f)
    ep2 = e2 / (1 - e2)
    mu = northing / (a * (1 - e2 / 4 - 3 * e2**2 / 64 - 5 * e2**3 / 256))
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    fp = (
        mu
        + (3 * e1 / 2 - 27 * e1**3 / 32) * math.sin(2 * mu)
        + (21 * e1**2 / 16 - 55 * e1**4 / 32) * math.sin(4 * mu)
        + (151 * e1**3 / 96) * math.sin(6 * mu)
        + (1097 * e1**4 / 512) * math.sin(8 * mu)
    )
    sin_fp = math.sin(fp)
    cos_fp = math.cos(fp)
    if abs(cos_fp) < 1e-12:
        return None
    tan_fp = math.tan(fp)
    c1 = ep2 * cos_fp**2
    t1 = tan_fp**2
    n1 = a / math.sqrt(1 - e2 * sin_fp**2)
    r1 = (a * (1 - e2)) / ((1 - e2 * sin_fp**2) ** 1.5)
    d = easting_offset / n1
    lat_rad = fp - (n1 * tan_fp / r1) * (
        d**2 / 2
        - (5 + 3 * t1 + 10 * c1 - 4 * c1**2 - 9 * ep2) * d**4 / 24
        + (61 + 90 * t1 + 298 * c1 + 45 * t1**2 - 252 * ep2 - 3 * c1**2) * d**6 / 720
    )
    lon_rad = math.radians(central_meridian) + (
        d
        - (1 + 2 * t1 + c1) * d**3 / 6
        + (5 - 2 * c1 + 28 * t1 - 3 * c1**2 + 8 * ep2 + 24 * t1**2) * d**5 / 120
    ) / cos_fp
    lon = math.degrees(lon_rad)
    lat = math.degrees(lat_rad)
    if not is_likely_lon_lat(lon, lat):
        return None
    return {"lon": lon, "lat": lat}


def decimal_from_dms(degrees: float, minutes: float = 0, seconds: float = 0) -> float:
    sign = -1 if degrees < 0 else 1
    return sign * (abs(degrees) + minutes / 60 + seconds / 3600)


def parse_dms_values(text: str) -> list[float]:
    pattern = re.compile(
        r"(-?\d{1,3})\s*(?:°|度)\s*(\d{1,2})?\s*(?:′|'|’|分)?\s*(\d{1,2}(?:\.\d+)?)?\s*(?:″|\"|”|秒)?"
    )
    values: list[float] = []
    for match in pattern.finditer(str(text)):
        values.append(decimal_from_dms(float(match.group(1)), float(match.group(2) or 0), float(match.group(3) or 0)))
    return values


def parse_dms_point_rows(text: str) -> list[dict[str, Any]]:
    dms = r"\d{1,3}\s*(?:°|度)\s*\d{1,2}\s*(?:′|'|’|分)\s*\d{1,2}(?:\.\d+)?\s*(?:″|\"|”|秒)?"
    pattern = re.compile(
        rf"(?m)^\s*(\d{{1,3}})\s+({dms})\s+({dms})(?:\s+(-?\d{{6,}}(?:\.\d+)?))?(?:\s+(-?\d{{7,}}(?:\.\d+)?))?"
    )
    points: list[dict[str, Any]] = []
    for match in pattern.finditer(str(text)):
        lon_values = parse_dms_values(match.group(2))
        lat_values = parse_dms_values(match.group(3))
        if not lon_values or not lat_values:
            continue
        point = normalized_point(match.group(1), lon_values[0], lat_values[0], source_format="lonlat_dms")
        if point:
            raw_x = as_float(match.group(4))
            raw_y = as_float(match.group(5))
            if raw_x is not None:
                point["raw_x"] = raw_x
            if raw_y is not None:
                point["raw_y"] = raw_y
            add_unique_point(points, point)
    return points


def numeric_values(text: str) -> list[float]:
    values = []
    for match in re.finditer(r"-?\d+(?:\.\d+)?", str(text)):
        try:
            values.append(float(match.group(0)))
        except ValueError:
            continue
    return values


def parse_explicit_numbered_pairs(text: str, coordinate_system: str = "") -> list[dict[str, Any]]:
    pattern = re.compile(
        r"(?<!\d)(\d{1,3})\s*[:：]\s*"
        r"(-?\d+(?:\.\d+)?)\s*[,，\s]+(-?\d+(?:\.\d+)?)"
    )
    points: list[dict[str, Any]] = []
    for match in pattern.finditer(str(text)):
        point = point_from_pair(match.group(1), float(match.group(2)), float(match.group(3)), coordinate_system or text)
        add_unique_point(points, point)
    return sorted(points, key=lambda item: int(item.get("id") or 0))


def normalized_point(
    point_id: Any,
    lon: float,
    lat: float,
    *,
    converted: bool = False,
    raw_x: float | None = None,
    raw_y: float | None = None,
    source_format: str = "lonlat_decimal",
) -> dict[str, Any] | None:
    if not is_likely_lon_lat(lon, lat):
        return None
    point: dict[str, Any] = {
        "id": str(point_id or ""),
        "lon": round(lon, 8),
        "lat": round(lat, 8),
        "converted": converted,
        "source_format": source_format,
    }
    if raw_x is not None:
        point["raw_x"] = raw_x
    if raw_y is not None:
        point["raw_y"] = raw_y
    return point


def point_from_pair(point_id: Any, first: float, second: float, coordinate_system: str = "", axis_order: str = "") -> dict[str, Any] | None:
    axis_order = axis_order.lower()
    projected_context = is_projected_context(f"{coordinate_system} {axis_order}")
    if "lat" in axis_order and "lon" in axis_order and axis_order.index("lat") < axis_order.index("lon"):
        point = normalized_point(point_id, second, first, source_format="lonlat_decimal")
        if point:
            return point
    if "lon" in axis_order or "经" in axis_order:
        point = normalized_point(point_id, first, second, source_format="lonlat_decimal")
        if point:
            return point
    if re.search(r"y\s*[,/]\s*x|y.*x", axis_order):
        converted = projected_to_lon_lat(second, first, coordinate_system)
        if converted:
            return normalized_point(point_id, converted["lon"], converted["lat"], converted=True, raw_x=second, raw_y=first, source_format="projected_xy")
        if projected_context:
            return None
    if projected_context:
        if is_likely_projected_xy(first, second, coordinate_system):
            converted = projected_to_lon_lat(first, second, coordinate_system)
            if converted:
                return normalized_point(point_id, converted["lon"], converted["lat"], converted=True, raw_x=first, raw_y=second, source_format="projected_xy")
        if is_likely_projected_xy(second, first, coordinate_system):
            converted = projected_to_lon_lat(second, first, coordinate_system)
            if converted:
                return normalized_point(point_id, converted["lon"], converted["lat"], converted=True, raw_x=second, raw_y=first, source_format="projected_xy")
        return None
    if is_likely_parsed_lon_lat(first, second):
        return normalized_point(point_id, first, second, source_format="lonlat_decimal")
    if is_likely_parsed_lon_lat(second, first):
        return normalized_point(point_id, second, first, source_format="lonlat_decimal")
    if is_likely_projected_xy(first, second, coordinate_system):
        converted = projected_to_lon_lat(first, second, coordinate_system)
        if converted:
            return normalized_point(point_id, converted["lon"], converted["lat"], converted=True, raw_x=first, raw_y=second, source_format="projected_xy")
    if is_likely_projected_xy(second, first, coordinate_system):
        converted = projected_to_lon_lat(second, first, coordinate_system)
        if converted:
            return normalized_point(point_id, converted["lon"], converted["lat"], converted=True, raw_x=second, raw_y=first, source_format="projected_xy")
    return None


def add_unique_point(points: list[dict[str, Any]], point: dict[str, Any] | None) -> None:
    if not point:
        return
    if not point.get("id"):
        point["id"] = str(len(points) + 1)
    duplicate = any(
        item.get("id") == point["id"]
        or (abs(float(item["lon"]) - point["lon"]) < 1e-8 and abs(float(item["lat"]) - point["lat"]) < 1e-8)
        for item in points
    )
    if not duplicate:
        points.append(point)


def point_from_number_triple(point_id: float, first: float, second: float, coordinate_system: str = "") -> dict[str, Any] | None:
    if not float(point_id).is_integer():
        return None
    point_no = int(point_id)
    if point_no <= 0 or point_no > 999:
        return None
    return point_from_pair(str(point_no), first, second, coordinate_system)


def best_numbered_point_group(values: list[float], coordinate_system: str = "") -> list[dict[str, Any]]:
    best: list[dict[str, Any]] = []
    best_score = -1
    for offset in range(3):
        group: list[dict[str, Any]] = []
        for index in range(offset, len(values) - 2, 3):
            add_unique_point(group, point_from_number_triple(values[index], values[index + 1], values[index + 2], coordinate_system))
        converted = sum(1 for item in group if item.get("converted"))
        score = len(group) * 10 + converted * 2
        if score > best_score:
            best = group
            best_score = score
    return sorted(best, key=lambda item: int(item.get("id") or 0))


def filter_outlier_points(points: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(points) < 4:
        return points
    converted_count = sum(1 for point in points if point.get("converted"))
    if converted_count >= len(points) - 1:
        points = [point for point in points if point.get("converted")]
    if len(points) < 4:
        return points

    filtered = points[:]
    while len(filtered) >= 4:
        median_lon = sorted(float(point["lon"]) for point in filtered)[len(filtered) // 2]
        median_lat = sorted(float(point["lat"]) for point in filtered)[len(filtered) // 2]
        distances = [
            ((float(point["lon"]) - median_lon) ** 2 + (float(point["lat"]) - median_lat) ** 2) ** 0.5
            for point in filtered
        ]
        sorted_distances = sorted(distances)
        median_distance = sorted_distances[len(sorted_distances) // 2]
        max_distance = max(distances)
        if max_distance <= max(0.5, median_distance * 8):
            break
        filtered.pop(distances.index(max_distance))
    return filtered


def parse_numbered_coordinate_rows(text: str, coordinate_system: str = "") -> list[dict[str, Any]]:
    points: list[dict[str, Any]] = []
    in_coordinate_block = False
    for line in str(text).splitlines():
        if re.search(r"坐标表|拐点号|序号\s*[| ]+X|经度|纬度|东经|北纬|X\s*[（(]?m[）)]?\s*[| ]+Y", line, re.I):
            in_coordinate_block = True
        values = numeric_values(line)
        if len(values) < 3:
            continue
        line_points = best_numbered_point_group(values, coordinate_system or text)
        if not line_points:
            continue
        has_converted = any(point.get("converted") for point in line_points)
        has_separators = bool(re.search(r"[|,，]|\s{2,}|经度|纬度|东经|北纬", line))
        if not has_converted and not in_coordinate_block and not has_separators:
            continue
        for point in line_points:
            add_unique_point(points, point)
    return sorted(points, key=lambda item: int(item.get("id") or 0))


def parse_coordinate_text(text: str, coordinate_system: str = "") -> list[dict[str, Any]]:
    if not text:
        return []
    raw_text = str(text)
    coordinate_system = coordinate_system or infer_coordinate_system(raw_text)
    explicit_points = parse_explicit_numbered_pairs(raw_text, coordinate_system)
    if len(explicit_points) >= 2:
        return filter_outlier_points(explicit_points)

    row_dms_points = parse_dms_point_rows(raw_text)
    if len(row_dms_points) >= 2:
        return filter_outlier_points(row_dms_points)

    dms_values = parse_dms_values(raw_text) if re.search(r"东经|北纬|经度|纬度|经纬度|°|度", raw_text, re.I) else []
    if len(dms_values) >= 2:
        dms_points: list[dict[str, Any]] = []
        for index in range(0, len(dms_values) - 1, 2):
            first = dms_values[index]
            second = dms_values[index + 1]
            if is_likely_parsed_lon_lat(first, second):
                add_unique_point(dms_points, normalized_point(str(len(dms_points) + 1), first, second, source_format="lonlat_dms"))
            elif is_likely_parsed_lon_lat(second, first):
                add_unique_point(dms_points, normalized_point(str(len(dms_points) + 1), second, first, source_format="lonlat_dms"))
        if dms_points:
            return filter_outlier_points(dms_points)

    points = parse_numbered_coordinate_rows(raw_text, coordinate_system)
    if len(points) >= 2:
        return filter_outlier_points(points)

    values = numeric_values(raw_text)
    if len(values) >= 6:
        for point in best_numbered_point_group(values, coordinate_system or raw_text):
            add_unique_point(points, point)
        if len(points) >= 2:
            return filter_outlier_points(points)

    for index in range(0, len(values) - 1, 2):
        add_unique_point(points, point_from_pair(str(len(points) + 1), values[index], values[index + 1], coordinate_system))
    return filter_outlier_points(points)


def points_from_ai(points_data: Any, coordinate_system: str = "", raw_text: str = "", axis_order: str = "") -> list[dict[str, Any]]:
    if not isinstance(points_data, list):
        return []
    points: list[dict[str, Any]] = []
    for index, item in enumerate(points_data, start=1):
        if not isinstance(item, dict):
            continue
        point_id = item.get("id") or item.get("point_no") or item.get("point_id") or index
        lon = as_float(item.get("lon") or item.get("lng") or item.get("longitude") or item.get("经度"))
        lat = as_float(item.get("lat") or item.get("latitude") or item.get("纬度"))
        if lon is not None and lat is not None:
            add_unique_point(points, normalized_point(point_id, lon, lat, source_format="lonlat_decimal"))
            continue
        first = as_float(item.get("x") or item.get("X") or item.get("northing") or item.get("纵坐标"))
        second = as_float(item.get("y") or item.get("Y") or item.get("easting") or item.get("横坐标"))
        if first is not None and second is not None:
            add_unique_point(points, point_from_pair(point_id, first, second, coordinate_system or raw_text, axis_order))
    return points


def bounds_for_points(points: list[dict[str, Any]]) -> dict[str, float] | None:
    if not points:
        return None
    return {
        "minLon": min(float(point["lon"]) for point in points),
        "maxLon": max(float(point["lon"]) for point in points),
        "minLat": min(float(point["lat"]) for point in points),
        "maxLat": max(float(point["lat"]) for point in points),
    }


def normalize_coordinate_geometries(items: Any) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return []
    geometries: list[dict[str, Any]] = []
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            continue
        raw_coordinates = str(
            item.get("raw_coordinates")
            or item.get("coordinates")
            or item.get("raw_text")
            or item.get("source_quote")
            or ""
        ).strip()
        coordinate_system = str(item.get("coordinate_system") or infer_coordinate_system(item.get("coordinate_system"), raw_coordinates)).strip()
        axis_order = str(item.get("axis_order") or "")
        points = points_from_ai(item.get("points"), coordinate_system, raw_coordinates, axis_order)
        if not points:
            points = parse_coordinate_text(raw_coordinates, coordinate_system)
        points = filter_outlier_points(points)
        if not raw_coordinates and points:
            raw_coordinates = "\n".join(
                f"{point.get('id')},{point.get('raw_x', point['lat'])},{point.get('raw_y', point['lon'])}"
                for point in points
            )
        geometry_type = str(item.get("geometry_type") or ("polygon" if len(points) >= 3 else "point" if len(points) == 1 else "raw_coordinate_table"))
        if points and geometry_type == "raw_coordinate_table":
            geometry_type = "polygon" if len(points) >= 3 else "point"
        has_converted = any(point.get("converted") for point in points)
        status = "converted_to_wgs84" if has_converted else "already_wgs84" if points else "unconverted"
        source_refs = item.get("source_refs")
        if not isinstance(source_refs, list):
            quote = item.get("source_quote") or raw_coordinates
            source_refs = [{"quote": str(quote)[:800]}] if quote else []
        geometries.append(
            {
                "name": str(item.get("name") or item.get("title") or f"坐标组{index}"),
                "source_type": str(item.get("source_type") or "资料"),
                "geometry_type": geometry_type,
                "coordinate_system": coordinate_system,
                "coordinate_format": str(item.get("coordinate_format") or (points[0].get("source_format") if points else "unknown")),
                "raw_coordinates": raw_coordinates,
                "normalized_coordinates": {"type": geometry_type, "points": points, "bounds": bounds_for_points(points)},
                "conversion_status": status,
                "source_refs": source_refs,
            }
        )
    return geometries


def geometry_preference_score(item: dict[str, Any]) -> int:
    text = " ".join(
        str(item.get(key) or "")
        for key in ("name", "coordinate_system", "coordinate_format", "raw_coordinates")
    )
    points = (item.get("normalized_coordinates") or {}).get("points") or []
    score = len(points) * 2
    if len(points) >= 3:
        score += 30
    years = [int(value) for value in re.findall(r"(?:19|20)\d{2}", text)]
    if years:
        score += min(max(years) - 1900, 140)
    if re.search(r"采矿权(?:范围|拐点|坐标)|采矿权坐标|采矿权拐点|矿区范围由\s*\d+\s*个拐点", text):
        score += 320
    if re.search(r"采矿许可证|新采矿许可证|换发采矿|延续|有效期限|现持有|当前|最新", text):
        score += 140
    if re.search(r"2000\s*国家大地坐标系|CGCS\s*2000", text, re.I):
        score += 80
    if re.search(r"矿区范围|矿权范围", text):
        score += 60
    if re.search(r"资源量估算|估算范围|储量估算|中心点坐标|地理极值", text):
        score -= 420
    if re.search(r"探矿权|勘查区|详查|延伸详查", text):
        score -= 220
    if re.search(r"原矿区|原采矿权|历史|1954\s*北京|1980\s*西安|北京\s*54|西安\s*80", text):
        score -= 260
    if re.search(r"不满足.*全国一张图|取整误差|相邻|间距|距离", text):
        score -= 160
    return score


def select_preferred_geometries(geometries: list[dict[str, Any]], limit: int = 1) -> list[dict[str, Any]]:
    drawable = [
        item for item in geometries
        if len((item.get("normalized_coordinates") or {}).get("points") or []) >= 1
    ]
    if not drawable:
        return geometries[:limit]
    drawable.sort(key=geometry_preference_score, reverse=True)
    return drawable[:limit]


def coordinate_sources_to_geometries(sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return select_preferred_geometries(normalize_coordinate_geometries(
        [
            {
                "name": source.get("title") or source.get("file_name") or "资料坐标",
                "source_type": source.get("source_type") or "资料",
                "geometry_type": "polygon",
                "coordinate_system": source.get("coordinate_system"),
                "raw_coordinates": source.get("raw_coordinates"),
                "source_refs": [
                    {
                        "file": source.get("file_name"),
                        "page": source.get("page_number"),
                        "quote": source.get("raw_coordinates"),
                    }
                ],
            }
            for source in sources
        ]
    ))
